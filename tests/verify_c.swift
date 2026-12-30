import Foundation
import Security

// Vault.query is compiled from the production source. No writes or UI.
guard CommandLine.arguments.count == 3, let fd = Int32(CommandLine.arguments[2]),
      SecKeychainSetUserInteractionAllowed(false) == errSecSuccess else { exit(4) }
var query = Vault.query(CommandLine.arguments[1])
query[kSecReturnData as String] = true
query[kSecUseAuthenticationUI as String] = kSecUseAuthenticationUIFail
var value: CFTypeRef?
let status = SecItemCopyMatching(query as CFDictionary, &value)
guard status == errSecSuccess, let data = value as? Data,
      data.count > 0, data.count <= 4096 else {
    exit(status == errSecItemNotFound ? 2 : 3)
}
try FileHandle(fileDescriptor:fd).write(contentsOf:data)
