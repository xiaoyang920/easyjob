package com.easyjob.service;

import com.easyjob.exception.BusinessException;
import com.easyjob.vo.DecorationSpec;
import com.easyjob.vo.DecorationSpec.ImageRule;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.mock.web.MockMultipartFile;
import javax.imageio.ImageIO;
import java.awt.image.BufferedImage;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import static org.junit.jupiter.api.Assertions.*;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.Base64;
import java.util.Map;
import java.util.zip.CRC32;

class FileStorageTests {
    private static final ImageRule PENDANT = DecorationSpec.SPEC.imageRule("avatarPendant", "image");
    @TempDir Path root;
    FileStorageService service(long pixels) { return new FileStorageService(root.toString(), "/uploads", pixels, 10000, 640, .8f, "covers"); }
    Path stored(Map<String, Object> upload) {
        return root.resolve(((String) upload.get("url")).substring("/uploads/".length()));
    }
    MockMultipartFile png(String filename, int width, int height) throws Exception {
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        ImageIO.write(new BufferedImage(width, height, BufferedImage.TYPE_INT_ARGB), "png", bytes);
        return new MockMultipartFile("file", filename, "image/png", bytes.toByteArray());
    }
    @Test void ownerCanDeleteButAnotherUserAndLegacyAddressesCannot() throws Exception {
        FileStorageService files = service(20000000);
        Map<String, String> result = files.upload(png("x.png", 20, 30), "articles", 7L);
        assertTrue(result.get("path").startsWith("articles/7/"));
        assertEquals(403, assertThrows(BusinessException.class, () -> files.delete(result.get("url"), 8L)).getCode());
        assertTrue(Files.exists(root.resolve(result.get("path"))));
        assertThrows(BusinessException.class, () -> files.delete("/uploads/articles/2025/01/01/old.png", 7L));
        files.delete(result.get("url"), 7L);
        assertFalse(Files.exists(root.resolve(result.get("path"))));
    }
    @Test void rejectsTraversalForeignUrlsAndEncodedPaths() {
        for (String url : new String[]{"/uploads/../x", "/uploads/articles/7/../../x", "/uploads/articles/7/%2e%2e/x", "https://other/x", "/uploads/articles\\7\\x"})
            assertThrows(BusinessException.class, () -> service(1000).delete(url, 7L), url);
    }
    @Test void rejectsFakeImagesMismatchedExtensionsAndExcessivePixels() throws Exception {
        assertThrows(BusinessException.class, () -> service(1000).upload(new MockMultipartFile("file", "x.jpg", "image/jpeg", "not a picture".getBytes()), "articles", 7L));
        MockMultipartFile mismatched = png("x.jpg", 10, 10);
        assertThrows(BusinessException.class, () -> service(1000).upload(mismatched, "articles", 7L));
        MockMultipartFile tooLarge = png("x.png", 40, 40);
        assertThrows(BusinessException.class, () -> service(1000).upload(tooLarge, "articles", 7L));
    }
    @Test void visionUploadIsJpegAndPreservesAspectRatio() throws Exception {
        Map<String, String> result = service(20000000).upload(png("portrait.png", 600, 3000), "ai-chat", 7L);
        Path file = root.resolve(result.get("path"));
        assertEquals(0xff, Files.readAllBytes(file)[0] & 0xff);
        BufferedImage image = ImageIO.read(file.toFile());
        assertEquals(1920, image.getHeight()); assertEquals(384, image.getWidth());
        assertEquals(0xffffff, image.getRGB(100,100) & 0xffffff);
    }
    @Test void thumbnailAddressOnlyReturnedForAnExistingImage() throws Exception {
        Map<String, String> result = service(20000000).upload(png("cover.png", 100, 60), "covers", 7L);
        assertNotNull(result.get("thumbUrl"));
        Path thumb = root.resolve(result.get("thumbUrl").substring("/uploads/".length()));
        assertTrue(Files.size(thumb) > 0);
        BufferedImage pixels = ImageIO.read(thumb.toFile());
        assertEquals(100, pixels.getWidth());
        assertEquals(60, pixels.getHeight());
        service(20000000).delete(result.get("url"), 7L);
        assertFalse(Files.exists(thumb));
    }

    @Test void portraitJpegIsOrientedBeforeReencodingForPhotoVisionAndBanner() throws Exception {
        ByteArrayOutputStream photo = new ByteArrayOutputStream();
        BufferedImage landscape = new BufferedImage(80, 50, BufferedImage.TYPE_INT_RGB);
        for (int y = 0; y < 50; y++) {
            for (int x = 0; x < 80; x++) landscape.setRGB(x, y, y < 25 ? 0xff0000 : 0x0000ff);
        }
        assertTrue(ImageIO.write(landscape, "jpeg", photo));
        byte[] exif = {'E', 'x', 'i', 'f', 0, 0, 'M', 'M', 0, 42, 0, 0, 0, 8,
                0, 1, 1, 18, 0, 3, 0, 0, 0, 1, 0, 6, 0, 0, 0, 0, 0, 0};
        byte[] original = photo.toByteArray();
        ByteArrayOutputStream input = new ByteArrayOutputStream();
        input.write(original, 0, 2);
        input.writeBytes(new byte[]{(byte) 0xff, (byte) 0xe1, 0, (byte) (exif.length + 2)});
        input.writeBytes(exif);
        input.write(original, 2, original.length - 2);
        MockMultipartFile file = new MockMultipartFile("file", "portrait.jpg", "image/jpeg", input.toByteArray());

        FileStorageService files = service(20_000_000);
        for (String category : new String[]{"articles", "ai-chat", "space-banners"}) {
            byte[] saved = category.equals("space-banners") ? files.prepareSpaceBanner(file)
                    : Files.readAllBytes(root.resolve(files.upload(file, category, 7L).get("path")));
            BufferedImage oriented = ImageIO.read(new ByteArrayInputStream(saved));
            assertEquals(50, oriented.getWidth(), category);
            assertEquals(80, oriented.getHeight(), category);
            assertTrue((oriented.getRGB(5, 10) & 255) > 180, category);
            assertTrue((oriented.getRGB(44, 10) >>> 16 & 255) > 180, category);
            assertFalse(new String(saved, StandardCharsets.ISO_8859_1).contains("Exif"), category);
        }
    }

    @Test void staticUploadsPreserveAlphaAndUseCategorySpecificSizeLimits() throws Exception {
        BufferedImage artwork = new BufferedImage(600, 300, BufferedImage.TYPE_INT_ARGB);
        artwork.setRGB(50, 60, 0x90204060);
        FileStorageService files = service(20_000_000);
        for (String format : new String[]{"png", "webp"}) {
            ByteArrayOutputStream file = new ByteArrayOutputStream();
            assertTrue(ImageIO.write(artwork, format, file));
            BufferedImage source = ImageIO.read(new ByteArrayInputStream(file.toByteArray()));
            MockMultipartFile upload = new MockMultipartFile("file", "art." + format, "image/" + format, file.toByteArray());
            Map<String, String> article = files.upload(upload, "articles", 7L);
            assertTrue(article.get("url").endsWith("." + format));
            BufferedImage stored = ImageIO.read(root.resolve(article.get("path")).toFile());
            assertEquals(source.getRGB(50, 60), stored.getRGB(50, 60));
            assertEquals(0, stored.getRGB(0, 0) >>> 24);
            Map<String, String> avatar = files.upload(upload, "avatars", 7L);
            BufferedImage scaled = ImageIO.read(root.resolve(avatar.get("path")).toFile());
            assertEquals(512, scaled.getWidth());
            assertEquals(256, scaled.getHeight());
            assertEquals(0, scaled.getRGB(0, 0) >>> 24);
        }
        assertEquals(1600, ImageIO.read(root.resolve(files.upload(png("cover.png", 1800, 10),
                "covers", 7L).get("path")).toFile()).getWidth());
        assertEquals(2048, ImageIO.read(root.resolve(files.upload(png("article.png", 2200, 10),
                "articles", 7L).get("path")).toFile()).getWidth());
    }

    @Test void keepsGifApngAndWebpFramesWhileRemovingPrivateMetadata() throws Exception {
        FileStorageService files = service(20_000_000);
        for (String format : ANIMATIONS.keySet()) {
            byte[] original = animation(format);
            Map<String, String> upload = files.upload(new MockMultipartFile("file", "animation." + format,
                    "image/" + format, original), "covers", 7L);
            assertTrue(upload.get("url").endsWith("." + format));
            assertFalse(upload.containsKey("thumbUrl"));
            byte[] saved = Files.readAllBytes(root.resolve(upload.get("path")));
            assertFalse(new String(saved, StandardCharsets.ISO_8859_1).contains("fixture-private-metadata"));
            if (format.equals("gif")) {
                var reader = ImageIO.getImageReadersByFormatName("gif").next();
                try (var stream = ImageIO.createImageInputStream(new ByteArrayInputStream(saved))) {
                    reader.setInput(stream);
                    assertEquals(2, reader.getNumImages(true));
                    assertEquals(0xffff0000, reader.read(0).getRGB(0, 0));
                    assertEquals(0xff00ff00, reader.read(1).getRGB(0, 0));
                } finally { reader.dispose(); }
            } else {
                String marker = format.equals("png") ? "fcTL" : "ANMF";
                assertEquals(2, new String(saved, StandardCharsets.ISO_8859_1).split(marker, -1).length - 1);
            }
        }
    }

    @Test void rejectsBrokenAnimationBlocksAndExcessiveFrameCounts() {
        FileStorageService files = service(20_000_000);
        for (String format : ANIMATIONS.keySet()) {
            byte[] original = animation(format);
            byte[] truncated = Arrays.copyOf(original, original.length - 2);
            if (format.equals("gif")) truncated[truncated.length - 1] = 0x3b; // A stored trailer alone is insufficient.
            assertThrows(BusinessException.class, () -> files.upload(new MockMultipartFile("file", "broken." + format,
                    "image/" + format, truncated), "comments", 7L));
        }
        byte[] manyFrames = animation("png");
        int type = new String(manyFrames, StandardCharsets.ISO_8859_1).indexOf("acTL");
        ByteBuffer.wrap(manyFrames).putInt(type + 4, 241);
        CRC32 crc = new CRC32();
        crc.update(manyFrames, type, 12);
        ByteBuffer.wrap(manyFrames).putInt(type + 12, (int) crc.getValue());
        assertTrue(assertThrows(BusinessException.class, () -> files.upload(new MockMultipartFile("file", "large.png",
                "image/png", manyFrames), "comments", 7L)).getMessage().contains("帧数"));
    }

    // Two 6×8 frames, red then green, with metadata and loop information.
    private static final Map<String, String> ANIMATIONS = Map.of(
            "gif", "R0lGODlhBgAIAIEAAP8AAAAAAAAAAAAAACH/C05FVFNDQVBFMi4wAwECAAAh/hhmaXh0dXJlLXByaXZhdGUtbWV0YWRhdGEA"
                    + "IfkEAAgAAAAsAAAAAAYACAAACA4AAQgcSLCgwYMIEw4MCAAh+QQBFAABACwAAAAABgAIAIEA/wAAAAAAAAAAAAAIDgABCBxIsKDBgwgTDgwIADs=",
            "png", "iVBORw0KGgoAAAANSUhEUgAAAAYAAAAICAYAAADaxo44AAAAIHRFWHRDb21tZW50AGZpeHR1cmUtcHJpdmF0ZS1tZXRhZGF0YXYPUMQAAAAI"
                    + "YWNUTAAAAAIAAAACHYPyXAAAABpmY1RMAAAAAAAAAAYAAAAIAAAAAAAAAAAAUAPoAADbk+GvAAAAFUlEQVR4nGP8z8DwnwELYMImOHglAJCM"
                    + "Ag5UHEIqAAAAGmZjVEwAAAABAAAABgAAAAgAAAAAAAAAAADIA+gAAKGWZ6oAAAAZZmRBVAAAAAJ4nGNk+M/wnwELYMImOHglAI+NAg6pvsQWAAAAAElFTkSuQmCC",
            "webp", "UklGRsYAAABXRUJQVlA4WAoAAAAKAAAABQAABwAAQU5JTQYAAAAAAAAAAgBBTk1GKAAAAAAAAAAAAAUAAAcAAFAAAAJWUDhMDwAAAC8F"
                    + "wAEABxD9j/4HIqL/AQBBTk1GKAAAAAAAAAAAAAUAAAcAAMgAAABWUDhMDwAAAC8FwAEAB9D/iP4HIqL/AQBFWElGOgAAAEV4aWYAAE1NACoA"
                    + "AAAIAAEBDgACAAAAGQAAABoAAAAAZml4dHVyZS1wcml2YXRlLW1ldGFkYXRhAAA=");

    private static byte[] animation(String format) {
        return Base64.getDecoder().decode(ANIMATIONS.get(format));
    }
    @Test void authenticationIsRequiredForStorageOperations() throws Exception {
        MockMultipartFile file = png("x.png",10,10);
        assertEquals(401, assertThrows(BusinessException.class, () -> service(1000).upload(file,"articles",null)).getCode());
        assertEquals(401, assertThrows(BusinessException.class, () -> service(1000).delete("/uploads/x",null)).getCode());
    }

    @Test void trueColorPngTransparencyKeySurvivesPendantUpload() throws Exception {
        BufferedImage rgb = new BufferedImage(256, 256, BufferedImage.TYPE_INT_RGB);
        rgb.setRGB(8, 9, 0xff103040);
        ByteArrayOutputStream source = new ByteArrayOutputStream();
        assertTrue(ImageIO.write(rgb, "png", source));
        byte[] png = source.toByteArray();
        assertEquals(2, png[25]); // RGB without an explicit alpha channel
        byte[] chunk = {'t', 'R', 'N', 'S', 0, 0x10, 0, 0x30, 0, 0x40};
        java.util.zip.CRC32 crc = new java.util.zip.CRC32();
        crc.update(chunk);
        ByteArrayOutputStream result = new ByteArrayOutputStream();
        java.io.DataOutputStream out = new java.io.DataOutputStream(result);
        out.write(png, 0, 33);
        out.writeInt(6);
        out.write(chunk);
        out.writeInt((int) crc.getValue());
        out.write(png, 33, png.length - 33);
        Map<String, Object> upload = service(20000000).uploadDecoration(new MockMultipartFile(
                "file", "rgb-color-key.png", "image/png", result.toByteArray()), PENDANT, 7L);
        BufferedImage stored = ImageIO.read(stored(upload).toFile());
        assertEquals(0, stored.getRGB(8, 9) >>> 24);
        assertEquals(255, stored.getRGB(0, 0) >>> 24);
    }

    @Test void pendantsRequireRealTransparencyAndStaticSquareArtwork() throws Exception {
        FileStorageService files = service(20000000);
        for (int size : new int[]{128, 1025}) assertThrows(BusinessException.class, () -> files.uploadDecoration(png("s.png", size, size), PENDANT, 7L));
        assertThrows(BusinessException.class, () -> files.uploadDecoration(png("s.png", 512, 256), PENDANT, 7L));
        assertThrows(BusinessException.class, () -> files.uploadDecoration(png("empty.png", 256, 256), PENDANT, 7L));
        BufferedImage pixels = new BufferedImage(512, 512, BufferedImage.TYPE_INT_ARGB);
        java.awt.Graphics2D brush = pixels.createGraphics();
        try { brush.fillRect(0, 0, 512, 512); } finally { brush.dispose(); }
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        ImageIO.write(pixels, "png", bytes);
        assertThrows(BusinessException.class, () -> files.uploadDecoration(new MockMultipartFile("file", "opaque.png", "image/png", bytes.toByteArray()), PENDANT, 7L));
        pixels.setRGB(256, 256, 0);
        for (String format : java.util.List.of("png", "webp")) {
            ByteArrayOutputStream encoded = new ByteArrayOutputStream();
            assertTrue(ImageIO.write(pixels, format, encoded));
            Map<String, Object> uploaded = files.uploadDecoration(new MockMultipartFile("file", "ring." + format,
                    "image/" + format, encoded.toByteArray()), PENDANT, 7L);
            String url = (String) uploaded.get("url");
            assertTrue(url.endsWith(".png"));
            BufferedImage stored = ImageIO.read(stored(uploaded).toFile());
            assertEquals(512, stored.getWidth());
            assertEquals(0, stored.getRGB(256, 256) >>> 24);
            assertEquals(512, files.requireDecorationImage(url, PENDANT, 7L).width());
            assertThrows(BusinessException.class, () -> files.requireDecorationImage(url, PENDANT, 8L));
            assertThrows(BusinessException.class, () -> files.requireDecorationImage("https://example.invalid/ring.png", PENDANT, 7L));
        }
        byte[] apng = bytes.toByteArray();
        System.arraycopy(new byte[]{'a', 'c', 'T', 'L'}, 0, apng, 12, 4);
        assertTrue(assertThrows(BusinessException.class, () -> files.uploadDecoration(
                new MockMultipartFile("file", "animated.png", "image/png", apng), PENDANT, 7L)).getMessage().contains("静态"));
        byte[] webp = "RIFFxxxxWEBPANIMxxxx".getBytes(java.nio.charset.StandardCharsets.US_ASCII);
        assertThrows(BusinessException.class, () -> files.uploadDecoration(
                new MockMultipartFile("file", "animated.webp", "image/webp", webp), PENDANT, 7L));
    }
    @Test void spaceBannerKeepsOriginalFramingAndCanOnlyBeRemovedThroughCustomization() throws Exception {
        FileStorageService files = service(20000000);
        byte[] prepared = files.prepareSpaceBanner(png("photo.png", 640, 800));
        try (java.util.stream.Stream<Path> entries = Files.list(root)) {
            assertEquals(0, entries.count());
        }
        Map<String, String> result = files.publishSpaceBanner(prepared, 7L);
        Path banner = root.resolve(result.get("path"));
        Path thumbnail = root.resolve(result.get("thumbUrl").substring("/uploads/".length()));
        assertTrue(banner.toString().endsWith(".webp"));
        BufferedImage image = ImageIO.read(banner.toFile());
        assertEquals(640, image.getWidth());
        assertEquals(800, image.getHeight());
        assertEquals(640, ImageIO.read(thumbnail.toFile()).getWidth());
        assertThrows(BusinessException.class, () -> files.delete(result.get("url"), 7L));
        files.discardSpaceBanner(result.get("url"), 7L);
        assertFalse(Files.exists(banner));
        assertFalse(Files.exists(thumbnail));
    }
    @Test void commentAttachmentsMustBeExistingCommentUploadsOwnedByTheAuthor() throws Exception {
        FileStorageService files=service(1000);
        Map<String, String> image=files.upload(png("comment.png",10,10),"comments",7L);
        assertDoesNotThrow(()->files.requireCommentImage(image.get("url"),7L));
        assertThrows(BusinessException.class,()->files.requireCommentImage(image.get("url"),8L));
        Map<String, String> articleImage=files.upload(png("article.png",10,10),"articles",7L);
        assertThrows(BusinessException.class,()->files.requireCommentImage(articleImage.get("url"),7L));
        files.delete(image.get("url"),7L);
        assertThrows(BusinessException.class,()->files.requireCommentImage(image.get("url"),7L));
    }
    @Test void commentAttachmentsRejectExternalInlineAndTraversalAddresses() {
        for(String url:new String[]{"https://example.org/x.png","data:image/png;base64,AAAA","/uploads/comments/7/../../x.png","/uploads/comments/7/2026/10/20/%2e.png"})
            assertThrows(BusinessException.class,()->service(1000).requireCommentImage(url,7L));
        assertEquals(401,assertThrows(BusinessException.class,()->service(1000).requireCommentImage("/uploads/x",null)).getCode());
    }
}
