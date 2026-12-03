// Generates this installation's OpenMetadata token-signing key pair.
//
// The OpenMetadata image ships one RSA key pair to every installation, so a
// token signed with it would be accepted by any of them. openmetadata-setup runs
// this once per installation, before the server first starts, and keeps the pair
// on the openmetadata-keys volume. Usage: java GenerateKeys.java PRIVATE PUBLIC
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.KeyPair;
import java.security.KeyPairGenerator;

public class GenerateKeys {
    public static void main(String[] args) throws Exception {
        if (args.length != 2) {
            System.err.println("usage: GenerateKeys PRIVATE_KEY_DER PUBLIC_KEY_DER");
            System.exit(2);
        }
        KeyPairGenerator generator = KeyPairGenerator.getInstance("RSA");
        generator.initialize(2048);
        KeyPair pair = generator.generateKeyPair();
        // PKCS#8 and X.509 DER, the formats OpenMetadata reads.
        Files.write(Path.of(args[0]), pair.getPrivate().getEncoded());
        Files.write(Path.of(args[1]), pair.getPublic().getEncoded());
    }
}
