import 'package:device_apps/application/gateway/gateway_notifier.dart';
import 'package:device_apps/application/gateway/gateway_state.dart';
import 'package:device_apps/application/problems/hiro_problems_notifier.dart';
import 'package:device_apps/core/logging/app_talker.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

class _Gateway extends GatewayNotifier {
  @override
  GatewayState build() => const GatewayState.connected(deviceId: 'd-1');

  void drop() => state = const GatewayState.disconnected();

  /// Reads as the app does, from the gateway's own ref: a problems provider that
  /// depended on the gateway would be a circle there.
  Future<bool> ask(Future<Map<String, dynamic>> Function(String) request) =>
      ref.read(hiroProblemsProvider.notifier).refresh(request);
}

const _close = {
  'id': 'limit:hiro-chat',
  'title': "Hiro's chat is close to its daily limit",
  'fix': r'$4.10 of $5 used today.',
  'since': null,
  'tone': 'warn',
};

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(ensureAppTalkerInitialized);

  late ProviderContainer container;

  setUp(() {
    container = ProviderContainer(
      overrides: [gatewayProvider.overrideWith(_Gateway.new)],
    );
    container.listen(hiroProblemsNowProvider, (_, _) {});
  });
  tearDown(() => container.dispose());

  _Gateway gateway() => container.read(gatewayProvider.notifier) as _Gateway;

  Future<bool> answer(Object? data) => gateway().ask((method) async {
    expect(method, 'problems.list');
    return {'status': 'ok', 'data': data};
  });

  test('shows what the core says, and nothing once it is over', () async {
    await answer({
      'problems': [
        _close,
        {'id': 'part:whatsapp', 'title': 'WhatsApp is down', 'tone': 'error'},
        {'title': 'a row without its id'},
      ],
    });
    final shown = container.read(hiroProblemsNowProvider);
    expect(shown.map((p) => (p.words, p.stopped)), [
      (r"Hiro's chat is close to its daily limit. $4.10 of $5 used today.", false),
      ('WhatsApp is down.', true),
    ]);
    await answer({'problems': []});
    expect(container.read(hiroProblemsNowProvider), isEmpty);
  });

  test('a failed read keeps the last answer and is logged once', () async {
    await answer({
      'problems': [_close],
    });
    final before = appTalker.history.length;
    await gateway().ask((_) async => throw Exception('no answer'));
    expect(await answer('not a map'), isFalse);
    expect(container.read(hiroProblemsNowProvider), hasLength(1));
    expect(appTalker.history.length - before, 1);
  });

  test('a phone that lost the line says nothing it cannot know', () async {
    await answer({
      'problems': [_close],
    });
    gateway().drop();
    await container.pump();
    expect(container.read(hiroProblemsNowProvider), isEmpty);
  });
}
