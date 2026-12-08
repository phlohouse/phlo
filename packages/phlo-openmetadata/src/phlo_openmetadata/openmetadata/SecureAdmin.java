// Replaces OpenMetadata's built-in admin password with the generated one.
//
// OpenMetadata creates its admin user with the password "admin" and offers no
// setting to change that, so openmetadata-admin-setup runs this once the server
// is healthy. It succeeds when the generated password already works, changes
// "admin" to it otherwise, and fails when neither password signs in, so a stack
// never keeps the built-in password unnoticed.
//
// Reads OPENMETADATA_URL (the API base), OPENMETADATA_USERNAME and
// OPENMETADATA_ADMIN_PASSWORD from its environment.
//
// With the argument "rotate" (phlo secrets rotate), it reads the admin's
// current password and a new one from two lines of standard input instead,
// and changes the first to the second.
import java.net.ConnectException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.Base64;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

public class SecureAdmin {
    private static final String BUILT_IN = "admin";
    private static final HttpClient HTTP =
            HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(10)).build();
    private static final Pattern TOKEN = Pattern.compile("\"accessToken\"\\s*:\\s*\"([^\"]+)\"");

    public static void main(String[] args) throws Exception {
        String base = env("OPENMETADATA_URL", "http://openmetadata:8585/api/v1");
        String username = env("OPENMETADATA_USERNAME", "admin");
        String email = username.contains("@") ? username : username + "@open-metadata.org";
        String name = email.substring(0, email.indexOf('@'));
        if (args.length > 0 && args[0].equals("rotate")) {
            java.io.BufferedReader input = new java.io.BufferedReader(
                    new java.io.InputStreamReader(System.in, StandardCharsets.UTF_8));
            String current = input.readLine();
            String next = input.readLine();
            if (current == null || next == null || next.isEmpty() || next.equals(BUILT_IN)) {
                fail("rotate needs the current and a new admin password on standard input");
            }
            // Already changed (an interrupted run being undone): nothing to do.
            if (login(base, email, next) != null && login(base, email, current) == null) {
                System.out.println("OpenMetadata admin already uses the new password");
                return;
            }
            change(base, email, name, current, next);
            System.out.println("OpenMetadata admin now uses the new password");
            return;
        }
        String password = env("OPENMETADATA_ADMIN_PASSWORD", "");
        if (password.isEmpty() || password.equals(BUILT_IN)) {
            fail("OPENMETADATA_PASSWORD is missing or is OpenMetadata's built-in password. "
                    + "Unset it in your shell and env files, then run phlo services start, "
                    + "which generates one");
        }

        if (login(base, email, password) != null) {
            System.out.println("OpenMetadata admin already uses the generated password");
            return;
        }
        if (login(base, email, BUILT_IN) == null) {
            fail("OpenMetadata accepts neither the generated nor the built-in admin password for "
                    + email + "; set OPENMETADATA_PASSWORD to the admin's current password");
        }
        change(base, email, name, BUILT_IN, password);
        System.out.println("OpenMetadata admin now uses the generated password");
    }

    private static void change(String base, String email, String name, String current, String password)
            throws Exception {
        String token = login(base, email, current);
        if (token == null) {
            fail("OpenMetadata does not accept the admin's current password for " + email);
        }
        String body = "{\"username\":" + json(name) + ",\"oldPassword\":" + json(current)
                + ",\"newPassword\":" + json(password) + ",\"confirmPassword\":" + json(password)
                + ",\"requestType\":\"SELF\"}";
        HttpResponse<String> changed = send(HttpRequest.newBuilder(URI.create(base + "/users/changePassword"))
                .header("Authorization", "Bearer " + token)
                .header("Content-Type", "application/json")
                .PUT(HttpRequest.BodyPublishers.ofString(body))
                .build());
        if (changed.statusCode() != 200) {
            fail("OpenMetadata refused the new admin password (HTTP " + changed.statusCode() + "): "
                    + changed.body());
        }
        if (login(base, email, password) == null || login(base, email, current) != null) {
            fail("OpenMetadata did not switch the admin to the new password");
        }
    }

    private static String login(String base, String email, String password) throws Exception {
        String encoded = Base64.getEncoder().encodeToString(password.getBytes(StandardCharsets.UTF_8));
        HttpResponse<String> response = send(HttpRequest.newBuilder(URI.create(base + "/users/login"))
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(
                        "{\"email\":" + json(email) + ",\"password\":" + json(encoded) + "}"))
                .build());
        if (response.statusCode() != 200) {
            return null;
        }
        Matcher match = TOKEN.matcher(response.body());
        return match.find() ? match.group(1) : null;
    }

    private static HttpResponse<String> send(HttpRequest request) throws Exception {
        // The server reports healthy before every API route answers; retry briefly.
        for (int attempt = 1; ; attempt++) {
            try {
                HttpResponse<String> response = HTTP.send(request, HttpResponse.BodyHandlers.ofString());
                if (response.statusCode() < 500 || attempt == 30) {
                    return response;
                }
            } catch (ConnectException exc) {
                if (attempt == 30) {
                    throw exc;
                }
            }
            Thread.sleep(2000);
        }
    }

    private static String json(String value) {
        StringBuilder out = new StringBuilder("\"");
        for (char c : value.toCharArray()) {
            switch (c) {
                case '"' -> out.append("\\\"");
                case '\\' -> out.append("\\\\");
                default -> {
                    if (c < 0x20) {
                        out.append(String.format("\\u%04x", (int) c));
                    } else {
                        out.append(c);
                    }
                }
            }
        }
        return out.append('"').toString();
    }

    private static String env(String name, String fallback) {
        String value = System.getenv(name);
        return value == null || value.isEmpty() ? fallback : value;
    }

    private static void fail(String message) {
        System.err.println("openmetadata-admin-setup: " + message);
        System.exit(1);
    }
}
