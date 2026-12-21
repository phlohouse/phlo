// Turn the stack's query identities into Trino's password and group files.
//
// Runs once per container start, as root, before Trino starts. Input: one
// "user<TAB>access<TAB>password" line per identity (phlo.plugins.compose.query_auth);
// "!" for the password marks a person who signs in through the identity provider.
// Output: password.db with PBKDF2 hashes only, never a password, and groups.txt
// putting each user in phlo_read or phlo_write, which access-control.json uses.
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.SecureRandom;
import java.util.HexFormat;
import java.util.LinkedHashSet;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.regex.Pattern;
import javax.crypto.SecretKeyFactory;
import javax.crypto.spec.PBEKeySpec;

public class QueryIdentities {
    // Trino 484 verifies PBKDF2WithHmacSHA1 with the stored hash's key length.
    private static final int ITERATIONS = 600_000;
    private static final Pattern USER = Pattern.compile("[a-z0-9][a-z0-9_.-]*");
    // People are named by the identity provider's token, often an email address.
    private static final Pattern PERSON = Pattern.compile("[a-z0-9][a-z0-9_.@+-]*");
    private static final String NO_PASSWORD = "!";

    public static void main(String[] args) throws Exception {
        if (args.length != 2) {
            fail("usage: QueryIdentities <identities file> <output directory>");
        }
        SecretKeyFactory pbkdf2 = SecretKeyFactory.getInstance("PBKDF2WithHmacSHA1");
        SecureRandom random = new SecureRandom();
        HexFormat hex = HexFormat.of();
        StringBuilder passwords = new StringBuilder();
        Map<String, Set<String>> groups = new TreeMap<>();
        groups.put("phlo_read", new LinkedHashSet<>());
        groups.put("phlo_write", new LinkedHashSet<>());
        Set<String> seen = new LinkedHashSet<>();
        for (String line : Files.readAllLines(Path.of(args[0]), StandardCharsets.UTF_8)) {
            if (line.isEmpty()) {
                continue;
            }
            String[] parts = line.split("\t", 3);
            if (parts.length != 3) {
                fail("an identity line must be user, access and password separated by tabs");
            }
            String user = parts[0];
            String access = parts[1];
            String password = parts[2];
            boolean person = NO_PASSWORD.equals(password);
            if (!(person ? PERSON : USER).matcher(user).matches()) {
                fail("not a valid user name: " + user);
            }
            if (!seen.add(user)) {
                fail("identity declared twice: " + user);
            }
            Set<String> group = groups.get("phlo_" + access);
            if (group == null) {
                fail(user + ": access must be read or write, not " + access);
            }
            if (person) {
                // Signs in with the identity provider's token: a group, no password.
                group.add(user);
                continue;
            }
            if (password.length() < 16) {
                fail(user + ": the password must have at least 16 characters");
            }
            byte[] salt = new byte[16];
            random.nextBytes(salt);
            PBEKeySpec spec = new PBEKeySpec(password.toCharArray(), salt, ITERATIONS, 256);
            byte[] hash = pbkdf2.generateSecret(spec).getEncoded();
            spec.clearPassword();
            passwords.append(user).append(':').append(ITERATIONS).append(':')
                    .append(hex.formatHex(salt)).append(':').append(hex.formatHex(hash)).append('\n');
            group.add(user);
        }
        if (seen.isEmpty()) {
            fail("no identities: nothing could sign in");
        }
        StringBuilder groupLines = new StringBuilder();
        for (Map.Entry<String, Set<String>> entry : groups.entrySet()) {
            if (!entry.getValue().isEmpty()) {
                groupLines.append(entry.getKey()).append(':')
                        .append(String.join(",", entry.getValue())).append('\n');
            }
        }
        Path out = Path.of(args[1]);
        Files.writeString(out.resolve("password.db"), passwords, StandardCharsets.UTF_8);
        Files.writeString(out.resolve("groups.txt"), groupLines, StandardCharsets.UTF_8);
        System.err.println("trino: " + seen.size() + " query identities: " + String.join(", ", seen));
    }

    private static void fail(String message) {
        System.err.println("trino: " + message);
        System.exit(1);
    }
}
