/// Where this app reaches the gateway, from the address its pairing code gave.
///
/// The code says `ws://gate.hiro.local`. The web version, opened at https, must
/// go by `wss`: a browser refuses a plain socket from an https page, and Hiro's
/// front door answers the same name at https too. Nothing else changes: the
/// phone app, a page at http, and an address with a number or a port keep the
/// code's own.
Uri gatewayAddress(String gatewayUrl, {required bool isWeb, required Uri page}) {
  final address = Uri.parse(gatewayUrl);
  final byName = address.host.endsWith('.local') && !address.hasPort;
  if (!isWeb || page.scheme != 'https' || address.scheme != 'ws' || !byName) {
    return address;
  }
  return address.replace(scheme: 'wss');
}
