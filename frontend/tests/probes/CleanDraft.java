import com.easyjob.utils.HtmlContentSanitizer;
import java.nio.charset.StandardCharsets;
import java.util.Base64;

public class CleanDraft {
    public static void main(String[] args) throws Exception {
        byte[] input = Base64.getDecoder().decode(System.in.readAllBytes());
        String html = new String(input, StandardCharsets.UTF_8);
        String clean = HtmlContentSanitizer.clean(html, true);
        System.out.print(Base64.getEncoder().encodeToString(clean.getBytes(StandardCharsets.UTF_8)));
    }
}
