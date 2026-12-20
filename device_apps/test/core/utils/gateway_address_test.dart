// The gateway's address follows the web version's own page (the https design,
// section 8): the pairing code always says http's.

import 'package:device_apps/core/utils/gateway_address.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  const code = 'ws://gate.hiro.local/ws';
  final http = Uri.parse('http://app.hiro.local/');
  final https = Uri.parse('https://app.hiro.local/');

  String reached(String url, {bool isWeb = true, required Uri page}) =>
      gatewayAddress(url, isWeb: isWeb, page: page).toString();

  test('a page at http keeps the address the code gave', () {
    expect(reached(code, page: http), code);
  });

  test('a page at https goes by wss', () {
    expect(reached(code, page: https), 'wss://gate.hiro.local/ws');
  });

  test('the phone app keeps the address the code gave', () {
    expect(reached(code, isWeb: false, page: Uri.parse('file:///')), code);
    expect(reached(code, isWeb: false, page: https), code);
  });

  test('an address with a port or a number, or wss already, stays', () {
    for (final url in [
      'ws://gate.hiro.local:8765',
      'ws://192.168.1.10',
      'wss://relay.example.com/ws',
    ]) {
      expect(reached(url, page: https), url);
    }
  });
}
