package com.easyjob.service;

import com.easyjob.exception.BusinessException;
import net.coobird.thumbnailator.util.exif.ExifUtils;
import net.coobird.thumbnailator.util.exif.Orientation;

import javax.imageio.stream.ImageInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.Set;
import java.util.zip.CRC32;

/** Inspects animation containers without allocating or flattening their frame rasters. */
final class UploadImageContainer {
    private static final int MAX_FRAMES = 240;
    private static final long MAX_ANIMATED_PIXELS = 100_000_000;
    private static final Set<String> PNG_RETAINED = Set.of("IHDR", "PLTE", "IDAT", "IEND", "tRNS",
            "acTL", "fcTL", "fdAT", "cHRM", "gAMA", "iCCP", "sBIT", "sRGB", "cICP", "mDCV", "cLLI", "bKGD", "pHYs");
    private static final Set<String> WEBP_RETAINED = Set.of("VP8X", "ICCP", "ALPH", "VP8 ", "VP8L", "ANIM", "ANMF");
    private static final byte[] EXIF_PREFIX = {'E', 'x', 'i', 'f', 0, 0};

    record Inspection(byte[] animation, Orientation orientation, int[] transparentColor) {}

    private record Chunk(String type, int start, int body, int length, int end) {}

    private UploadImageContainer() {}

    static Orientation jpegOrientation(ImageInputStream stream) throws IOException {
        stream.mark();
        try {
            stream.setByteOrder(ByteOrder.BIG_ENDIAN);
            if (stream.readUnsignedShort() != 0xffd8) return null;
            while (stream.read() == 0xff) {
                int marker;
                do {
                    marker = stream.read();
                } while (marker == 0xff);
                if (marker < 0 || marker == 0xda || marker == 0xd9) break;
                if (marker == 1 || (marker >= 0xd0 && marker <= 0xd7)) continue;
                int length = stream.readUnsignedShort() - 2;
                if (length < 0) break;
                if (marker == 0xe1) {
                    byte[] segment = new byte[length];
                    stream.readFully(segment);
                    if (segment.length >= 14 && hasExifPrefix(segment, 0, segment.length)) {
                        return readExif(segment);
                    }
                } else {
                    stream.seek(stream.getStreamPosition() + length);
                }
            }
            return null;
        } finally {
            stream.reset();
        }
    }

    static Inspection inspect(byte[] data, String format, int width, int height) {
        return switch (format) {
            case "gif" -> inspectGif(data, width, height);
            case "png" -> inspectPng(data, width, height);
            case "webp" -> inspectWebp(data, width, height);
            default -> throw new IllegalArgumentException("Unsupported image container " + format);
        };
    }

    private static Inspection inspectGif(byte[] data, int width, int height) {
        int position = 13 + gifColorTable(data[10]);
        require(position < data.length);
        ByteArrayOutputStream cleaned = new ByteArrayOutputStream();
        cleaned.write(data, 0, position);
        int frames = 0;
        while (position < data.length) {
            int start = position;
            int marker = data[position++] & 0xff;
            if (marker == 0x3b) {
                require(position == data.length && frames > 0);
                cleaned.write(marker);
                return new Inspection(frames > 1 ? cleaned.toByteArray() : null, null, null);
            }
            if (marker == 0x21) {
                require(position + 1 < data.length);
                int label = data[position++] & 0xff;
                int size = data[position] & 0xff;
                if (label == 0xf9) require(size == 4 && position + 5 < data.length && data[position + 5] == 0);
                if (label == 0x01) require(size == 12);
                if (label == 0xff) require(size == 11);
                boolean looping = label == 0xff
                        && ("NETSCAPE2.0".equals(ascii(data, position + 1, 11))
                        || "ANIMEXTS1.0".equals(ascii(data, position + 1, 11)));
                int end = gifBlocksEnd(data, position);
                if (label == 0xf9 || label == 0x01) {
                    cleaned.write(data, start, end - start);
                } else if (looping && end - position >= 17 && data[position + 12] == 3 && data[position + 13] == 1) {
                    cleaned.write(data, start, position + 16 - start);
                    cleaned.write(0);
                }
                position = end;
                continue;
            }
            require(marker == 0x2c && position + 9 < data.length);
            frameBounds(width, height, uint16le(data, position), uint16le(data, position + 2),
                    uint16le(data, position + 4), uint16le(data, position + 6));
            position += 9 + gifColorTable(data[position + 8]);
            require(position + 1 < data.length && data[position] >= 2 && data[position] <= 8 && data[position + 1] != 0);
            position = gifBlocksEnd(data, position + 1);
            checkBudget(++frames, width, height);
            cleaned.write(data, start, position - start);
        }
        throw invalid();
    }

    private static int gifColorTable(int flags) {
        return (flags & 0x80) == 0 ? 0 : 3 * (2 << (flags & 7));
    }

    private static int gifBlocksEnd(byte[] data, int position) {
        int length;
        do {
            require(position < data.length);
            length = data[position++] & 0xff;
            require(length <= data.length - position);
            position += length;
        } while (length != 0);
        return position;
    }

    private static int uint16le(byte[] data, int offset) {
        return (data[offset] & 0xff) | (data[offset + 1] & 0xff) << 8;
    }

    private static Inspection inspectPng(byte[] data, int width, int height) {
        ByteBuffer numbers = ByteBuffer.wrap(data);
        ByteArrayOutputStream cleaned = new ByteArrayOutputStream();
        cleaned.write(data, 0, 8);
        boolean trueColor = false, idat = false, idatClosed = false, idatHasData = false;
        boolean idatFrame = false, frameHasData = false;
        int sequence = 0, frames = 0, declaredFrames = 0;
        Orientation orientation = null;
        int[] transparentColor = null;
        CRC32 checksum = new CRC32();
        for (int position = 8; position < data.length; ) {
            Chunk chunk = chunk(data, numbers, position, data.length, true);
            int body = chunk.body();
            checksum.reset();
            checksum.update(data, position + 4, chunk.length() + 4);
            require((int) checksum.getValue() == numbers.getInt(chunk.end() - 4));
            if (PNG_RETAINED.contains(chunk.type())) cleaned.write(data, position, chunk.end() - position);
            position = chunk.end();
            if (idat && !chunk.type().equals("IDAT")) idatClosed = true;
            switch (chunk.type()) {
                case "IHDR" -> {
                    require(chunk.start() == 8 && chunk.length() == 13);
                    trueColor = data[body + 9] == 2;
                }
                case "tRNS" -> {
                    if (trueColor && chunk.length() == 6) transparentColor = new int[]{
                            Short.toUnsignedInt(numbers.getShort(body)), Short.toUnsignedInt(numbers.getShort(body + 2)),
                            Short.toUnsignedInt(numbers.getShort(body + 4))};
                }
                case "eXIf" -> {
                    orientation = exifOrientation(data, chunk);
                    if (hasOrientation(orientation)) writePngOrientation(cleaned, orientation);
                }
                case "acTL" -> {
                    require(chunk.length() == 8 && !idat && declaredFrames == 0);
                    declaredFrames = numbers.getInt(body);
                    require(declaredFrames > 0);
                    checkBudget(declaredFrames, width, height);
                }
                case "fcTL" -> {
                    require(declaredFrames > 0 && frames < declaredFrames && (frames == 0 || frameHasData)
                            && chunk.length() == 26 && numbers.getInt(body) == sequence++);
                    int frameWidth = numbers.getInt(body + 4), frameHeight = numbers.getInt(body + 8);
                    frameBounds(width, height, numbers.getInt(body + 12), numbers.getInt(body + 16), frameWidth, frameHeight);
                    require((idat || (frameWidth == width && frameHeight == height))
                            && (data[body + 24] & 0xff) <= 2 && (data[body + 25] & 0xff) <= 1);
                    frames++;
                    idatFrame = !idat;
                    frameHasData = false;
                }
                case "fdAT" -> {
                    require(idat && !idatFrame && frames > 0 && chunk.length() > 4 && numbers.getInt(body) == sequence++);
                    frameHasData = true;
                }
                case "IDAT" -> {
                    require(!idatClosed && (frames == 0 || idatFrame));
                    idat = true;
                    if (chunk.length() > 0) {
                        idatHasData = true;
                        if (idatFrame) frameHasData = true;
                    }
                }
                case "IEND" -> {
                    require(idatHasData && chunk.length() == 0 && position == data.length && frames == declaredFrames
                            && (frames == 0 || frameHasData));
                    return new Inspection(frames > 0 ? cleaned.toByteArray() : null, orientation, transparentColor);
                }
                default -> {
                    // An unknown critical chunk can affect the rendered image.
                    require(PNG_RETAINED.contains(chunk.type()) || Character.isLowerCase(chunk.type().charAt(0)));
                }
            }
        }
        throw invalid();
    }

    private static Inspection inspectWebp(byte[] data, int width, int height) {
        ByteBuffer numbers = ByteBuffer.wrap(data).order(ByteOrder.LITTLE_ENDIAN);
        require(Integer.toUnsignedLong(numbers.getInt(4)) == data.length - 8L);
        ByteArrayOutputStream cleaned = new ByteArrayOutputStream();
        cleaned.write(data, 0, 12);
        boolean animationFlag = false, hasAnimationHeader = false, still = false;
        Orientation orientation = null;
        int frames = 0;
        for (int position = 12; position < data.length; ) {
            Chunk part = chunk(data, numbers, position, data.length, false);
            switch (part.type()) {
                case "VP8X" -> {
                    require(position == 12 && part.length() == 10);
                    animationFlag = (data[part.body()] & 2) != 0;
                }
                case "ANIM" -> {
                    require(animationFlag && !hasAnimationHeader && part.length() == 6);
                    hasAnimationHeader = true;
                }
                case "ANMF" -> {
                    require(hasAnimationHeader && part.length() > 16);
                    int payloadEnd = validateWebpFrame(data, numbers, part, width, height);
                    checkBudget(++frames, width, height);
                    // Keep only the frame control, alpha, and bitstream subchunks.
                    cleaned.write(data, position, 4);
                    cleaned.writeBytes(ByteBuffer.allocate(4).order(ByteOrder.LITTLE_ENDIAN)
                            .putInt(payloadEnd - part.body()).array());
                    cleaned.write(data, part.body(), payloadEnd - part.body());
                    position = part.end();
                    continue;
                }
                case "VP8 ", "VP8L" -> {
                    require(!animationFlag && !still);
                    still = true;
                }
                case "EXIF" -> {
                    orientation = exifOrientation(data, part);
                    if (hasOrientation(orientation)) {
                        byte[] tag = orientationTag(orientation);
                        boolean prefixed = hasExifPrefix(data, part.body(), part.length());
                        int length = tag.length + (prefixed ? EXIF_PREFIX.length : 0);
                        cleaned.writeBytes("EXIF".getBytes(StandardCharsets.US_ASCII));
                        cleaned.writeBytes(ByteBuffer.allocate(4).order(ByteOrder.LITTLE_ENDIAN).putInt(length).array());
                        if (prefixed) cleaned.writeBytes(EXIF_PREFIX);
                        cleaned.writeBytes(tag);
                    }
                }
                default -> {}
            }
            if (WEBP_RETAINED.contains(part.type())) cleaned.write(data, position, part.end() - position);
            position = part.end();
        }
        require(animationFlag ? frames > 0 : still);
        if (!animationFlag) return new Inspection(null, orientation, null);
        byte[] animation = cleaned.toByteArray();
        ByteBuffer.wrap(animation).order(ByteOrder.LITTLE_ENDIAN).putInt(4, animation.length - 8);
        animation[20] = (byte) ((animation[20] & ~0x0c) | (hasOrientation(orientation) ? 0x08 : 0));
        return new Inspection(animation, orientation, null);
    }

    private static int validateWebpFrame(byte[] data, ByteBuffer numbers, Chunk frame, int width, int height) {
        int body = frame.body();
        int frameWidth = 1 + uint24(data, body + 6), frameHeight = 1 + uint24(data, body + 9);
        frameBounds(width, height, 2 * uint24(data, body), 2 * uint24(data, body + 3), frameWidth, frameHeight);
        require((data[body + 15] & 0xfc) == 0);
        int position = body + 16;
        Chunk image = chunk(data, numbers, position, frame.end(), false);
        if ("ALPH".equals(image.type())) {
            require(image.length() > 1);
            image = chunk(data, numbers, image.end(), frame.end(), false);
            require("VP8 ".equals(image.type()));
        }
        int imageStart = image.body();
        if ("VP8L".equals(image.type())) {
            require(image.length() > 5 && data[imageStart] == 0x2f);
            int bits = numbers.getInt(imageStart + 1);
            require(frameWidth == 1 + (bits & 0x3fff) && frameHeight == 1 + ((bits >>> 14) & 0x3fff));
        } else {
            require("VP8 ".equals(image.type()) && image.length() > 10
                    && (data[imageStart] & 1) == 0 && data[imageStart + 3] == (byte) 0x9d
                    && data[imageStart + 4] == 1 && data[imageStart + 5] == 0x2a
                    && frameWidth == (uint16le(data, imageStart + 6) & 0x3fff)
                    && frameHeight == (uint16le(data, imageStart + 8) & 0x3fff));
        }
        for (int next = image.end(); next < frame.end(); ) {
            Chunk extra = chunk(data, numbers, next, frame.end(), false);
            require(!WEBP_RETAINED.contains(extra.type()));
            next = extra.end();
        }
        return image.end();
    }

    private static Chunk chunk(byte[] data, ByteBuffer numbers, int position, int limit, boolean png) {
        require(limit - position >= 8);
        long length = Integer.toUnsignedLong(numbers.getInt(png ? position : position + 4));
        int body = position + 8;
        long paddedLength = length + (png ? 4 : length % 2);
        require(paddedLength <= limit - body);
        return new Chunk(ascii(data, png ? position + 4 : position, 4), position, body, (int) length,
                body + (int) paddedLength);
    }

    private static String ascii(byte[] data, int start, int length) {
        require(length <= data.length - start);
        return new String(data, start, length, StandardCharsets.US_ASCII);
    }

    private static int uint24(byte[] data, int offset) {
        return uint16le(data, offset) | (data[offset + 2] & 0xff) << 16;
    }

    private static Orientation exifOrientation(byte[] data, Chunk chunk) {
        if (chunk.length() < 8 || chunk.length() > 256 * 1024) return null;
        if (hasExifPrefix(data, chunk.body(), chunk.length()))
            return readExif(Arrays.copyOfRange(data, chunk.body(), chunk.body() + chunk.length()));
        byte[] exif = Arrays.copyOf(EXIF_PREFIX, EXIF_PREFIX.length + chunk.length());
        System.arraycopy(data, chunk.body(), exif, EXIF_PREFIX.length, chunk.length());
        return readExif(exif);
    }

    private static boolean hasExifPrefix(byte[] data, int position, int length) {
        return length >= EXIF_PREFIX.length && Arrays.equals(data, position, position + EXIF_PREFIX.length,
                EXIF_PREFIX, 0, EXIF_PREFIX.length);
    }

    private static Orientation readExif(byte[] exif) {
        try {
            return ExifUtils.getOrientationFromExif(exif);
        } catch (RuntimeException malformedMetadata) {
            return null;
        }
    }

    private static boolean hasOrientation(Orientation orientation) {
        return orientation != null && orientation != Orientation.TOP_LEFT;
    }

    private static byte[] orientationTag(Orientation orientation) {
        // TIFF header and a single IFD entry, with all other EXIF fields removed.
        return ByteBuffer.allocate(26).putShort((short) 0x4d4d).putShort((short) 42).putInt(8)
                .putShort((short) 1).putShort((short) 0x0112).putShort((short) 3).putInt(1)
                .putShort((short) (orientation.ordinal() + 1)).putShort((short) 0).putInt(0).array();
    }

    private static void writePngOrientation(ByteArrayOutputStream output, Orientation orientation) {
        ByteBuffer chunk = ByteBuffer.allocate(38).putInt(26)
                .put("eXIf".getBytes(StandardCharsets.US_ASCII)).put(orientationTag(orientation));
        CRC32 checksum = new CRC32();
        checksum.update(chunk.array(), 4, 30);
        output.writeBytes(chunk.putInt((int) checksum.getValue()).array());
    }

    private static void frameBounds(int width, int height, int x, int y, int frameWidth, int frameHeight) {
        require(x >= 0 && y >= 0 && frameWidth > 0 && frameHeight > 0
                && frameWidth <= width - x && frameHeight <= height - y);
    }

    private static void checkBudget(int frames, int width, int height) {
        if (frames > MAX_FRAMES || (long) width * height * frames > MAX_ANIMATED_PIXELS)
            throw new BusinessException("动图帧数或像素总数过大，请缩小后上传");
    }

    private static void require(boolean condition) {
        if (!condition) throw invalid();
    }

    private static BusinessException invalid() {
        return new BusinessException("图片数据不完整");
    }
}
