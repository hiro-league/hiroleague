// The app's connection to the gateway, on a real socket (Ground B phase 2):
// a small gateway on a free port of 127.0.0.1 speaks the sign-in as the real
// one does, and drops or refuses the app on cue.

import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:device_apps/core/constants/app_constants.dart';
import 'package:device_apps/core/logging/app_talker.dart';
import 'package:device_apps/data/remote/gateway/gateway_auth_handler.dart';
import 'package:device_apps/data/remote/gateway/gateway_client.dart';
import 'package:device_apps/data/remote/gateway/gateway_protocol.dart';
import 'package:device_apps/data/remote/gateway/reconnect_policy.dart';
import 'package:device_apps/domain/models/identity/attestation.dart';
import 'package:device_apps/domain/models/identity/device_identity.dart';
import 'package:device_apps/domain/services/crypto_service.dart';
import 'package:flutter_test/flutter_test.dart';

/// The gateway's side: a challenge, then auth_ok or auth_failed after
/// [signInDelay]; frames that arrive before the answer are kept apart.
class _Gateway {
  late HttpServer _server;
  final _open = <WebSocket>[];
  final framesAfterSignIn = <Map<String, dynamic>>[];
  final framesDuringSignIn = <Map<String, dynamic>>[];
  int signIns = 0;
  bool refuse = false;
  // auth_failed's code, as the gateway sends it for an app too old (Ground B phase 3)
  String? refuseCode;
  Map<String, dynamic>? lastAuthResponse;
  Duration signInDelay = Duration.zero;

  String get url => 'ws://127.0.0.1:${_server.port}';

  Future<void> start() async {
    _server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    _server.listen((request) async {
      final ws = await WebSocketTransformer.upgrade(request);
      _open.add(ws);
      _serve(ws);
    });
  }

  void _serve(WebSocket ws) {
    var signedIn = false;
    ws.add(jsonEncode({'type': 'auth_challenge', 'nonce': '00112233'}));
    ws.listen((raw) {
      final frame = jsonDecode(raw as String) as Map<String, dynamic>;
      if (signedIn) {
        framesAfterSignIn.add(frame);
      } else if (frame['type'] == 'auth_response') {
        signIns++;
        lastAuthResponse = frame;
        Future.delayed(signInDelay, () {
          if (refuse) {
            ws.add(jsonEncode({
              'type': 'auth_failed',
              'reason': refuseCode == null ? 'device no longer paired' : 'update the app',
              'code': ?refuseCode,
            }));
            ws.close(4003, 'device no longer paired');
          } else {
            signedIn = true;
            ws.add(jsonEncode({'type': 'auth_ok', 'device_id': 'phone-1'}));
          }
        });
      } else {
        framesDuringSignIn.add(frame);
      }
    }, onDone: () => _open.remove(ws));
  }

  /// The line drops: every open socket closes.
  Future<void> dropEveryone() async {
    for (final ws in [..._open]) {
      await ws.close();
    }
  }

  int get openSockets => _open.length;

  Future<void> stop() async {
    await dropEveryone();
    await _server.close(force: true);
  }
}

Future<void> _until(bool Function() check, {Duration timeout = const Duration(seconds: 5)}) async {
  final deadline = DateTime.now().add(timeout);
  while (!check()) {
    if (DateTime.now().isAfter(deadline)) {
      fail('timed out');
    }
    await Future<void>.delayed(const Duration(milliseconds: 10));
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  late _Gateway gateway;
  late GatewayClient client;
  late DeviceIdentity identity;
  final updates = <GatewayClientUpdate>[];
  StreamSubscription<GatewayClientUpdate>? listening;

  setUpAll(() async {
    await ensureAppTalkerInitialized();
    final keys = await CryptoService().generateKeypair();
    identity = DeviceIdentity(
      deviceId: keys.deviceId,
      seedBase64: keys.seedBase64,
      publicKeyBase64: keys.publicKeyBase64,
      gatewayUrl: '',
      attestation: const DeviceAttestation(blob: 'b', desktopSignature: 's'),
    );
  });

  setUp(() async {
    gateway = _Gateway();
    await gateway.start();
    updates.clear();
  });

  tearDown(() async {
    await client.stop();
    await listening?.cancel();
    await gateway.stop();
  });

  // A long first backoff: a reconnect that happens fast happened because it
  // was asked to, not because the wait ran out.
  void startClient({Duration firstWait = const Duration(seconds: 30)}) {
    client = GatewayClient(
      authHandler: GatewayAuthHandler(CryptoService()),
      protocol: const GatewayProtocol(),
      reconnectPolicy: ReconnectPolicy(initialDelay: firstWait, maxDelay: firstWait),
    );
    listening = client.updates.listen(updates.add);
    client.start(gatewayUrl: gateway.url, identity: identity);
  }

  bool connected() => updates.isNotEmpty && updates.last is GatewayClientConnected;

  Map<String, dynamic> message(String id) => {'routing': {'id': id}};

  test('nothing is sent while signing in, and send says it did not go', () async {
    gateway.signInDelay = const Duration(milliseconds: 300);
    startClient();
    await _until(() => gateway.signIns == 1);

    expect(client.send(message('early')), isFalse);
    await _until(connected);
    expect(client.send(message('after')), isTrue);
    await _until(() => gateway.framesAfterSignIn.isNotEmpty);

    expect(gateway.framesDuringSignIn, isEmpty);
    expect(
      gateway.framesAfterSignIn.map((f) => f['payload']['routing']['id']),
      ['after'],
    );
  });

  test('a refused device stops trying and says so for good', () async {
    gateway.refuse = true;
    startClient(firstWait: const Duration(milliseconds: 50));
    await _until(() => updates.any((u) => u is GatewayClientError));

    final error = updates.whereType<GatewayClientError>().single;
    expect(error.permanent, isTrue);
    expect(error.updateApp, isFalse);
    expect(error.message, 'device no longer paired');
    await Future<void>.delayed(const Duration(milliseconds: 500));
    expect(gateway.signIns, 1, reason: 'no retry after a refusal');
  });

  test('the app says its own version when it signs in', () async {
    startClient();
    await _until(connected);

    expect(gateway.lastAuthResponse?['app_version'], AppConstants.appVersion);
  });

  test('an app too old for the core is told to update, not to pair again', () async {
    gateway.refuse = true;
    gateway.refuseCode = 'update_app';
    startClient(firstWait: const Duration(milliseconds: 50));
    await _until(() => updates.any((u) => u is GatewayClientError));

    final error = updates.whereType<GatewayClientError>().single;
    expect(error.permanent, isTrue);
    expect(error.updateApp, isTrue);
    await Future<void>.delayed(const Duration(milliseconds: 500));
    expect(gateway.signIns, 1, reason: 'no retry until the app is updated');
  });

  test('a dropped line waits its turn, and a kick reconnects at once', () async {
    startClient();
    await _until(connected);

    await gateway.dropEveryone();
    await _until(() => updates.last is GatewayClientDisconnected);
    await Future<void>.delayed(const Duration(milliseconds: 300));
    expect(gateway.signIns, 1, reason: 'still waiting out the backoff');

    client.kick(); // the app came back to the front
    await _until(() => gateway.signIns == 2 && connected());
  });

  test('a quiet line dropped by the app reconnects at once', () async {
    startClient();
    await _until(connected);

    client.dropConnection();
    await _until(() => gateway.signIns == 2 && connected(), timeout: const Duration(seconds: 3));
  });

  test('stopping while signing in closes the socket being opened', () async {
    gateway.signInDelay = const Duration(seconds: 5);
    startClient();
    await _until(() => gateway.signIns == 1);

    await client.stop();
    await _until(() => gateway.openSockets == 0);
  });

  test('twenty drops in a row: it comes back each time and ends connected', () async {
    startClient(firstWait: const Duration(milliseconds: 20));
    for (var i = 1; i <= 20; i++) {
      await _until(() => gateway.signIns == i && connected());
      await gateway.dropEveryone();
    }
    await _until(() => gateway.signIns == 21 && connected());
    expect(client.send(message('still works')), isTrue);
    await _until(() => gateway.framesAfterSignIn.isNotEmpty);
  });
}
