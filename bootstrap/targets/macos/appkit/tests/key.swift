// Test-only key pair. Only the public key and the signature leave this
// process, which exits after signing the one disposable update archive.
import Foundation
import CryptoKit

let key = Curve25519.Signing.PrivateKey()
print(key.publicKey.rawRepresentation.base64EncodedString())
fflush(stdout)
if let path = readLine() {
    let archive = try Data(contentsOf: URL(fileURLWithPath: path))
    let signature = try key.signature(for: archive)
    print(signature.base64EncodedString())
}
