import 'package:riverpod_annotation/riverpod_annotation.dart';

import '../../core/utils/logger.dart';
import '../../domain/models/hiro_problem/hiro_problem.dart';
import '../gateway/gateway_notifier.dart';
import '../gateway/gateway_state.dart';

part 'hiro_problems_notifier.g.dart';

final _log = Logger.get('HiroProblems');

/// What is wrong with Hiro now (`problems.list`), for the warning on the chat.
/// The core tells the owner's phones only: another person's get an empty list.
///
/// Read at each connect, when the core says it changed (`resource.changed`), and
/// now and then while a chat is open. It never watches the gateway, which reads
/// it; [hiroProblemsNow] does.
@Riverpod(keepAlive: true)
class HiroProblemsNotifier extends _$HiroProblemsNotifier {
  bool _failing = false;

  @override
  List<HiroProblem> build() => const [];

  /// Another pairing begins: what was known was the last one's.
  void clear() => state = const [];

  /// Whether the core answered.
  Future<bool> refresh(
    Future<Map<String, dynamic>> Function(String method) request,
  ) async {
    try {
      final response = await request('problems.list');
      final data = response['data'];
      final rows = data is Map ? data['problems'] : null;
      if (rows is! List) {
        throw const FormatException('problems.list without its list');
      }
      state = [for (final row in rows) ?HiroProblem.tryParse(row)];
      _failing = false;
      return true;
    } catch (e) {
      // Asked again and again: said once, until it works again
      if (!_failing) {
        _log.warning(
          "Couldn't read what is wrong with Hiro",
          fields: {'error': e.toString()},
        );
      }
      _failing = true;
      return false;
    }
  }
}

/// The problems to show: known only while connected, since a phone that is away
/// can't tell whether it is still so.
@riverpod
List<HiroProblem> hiroProblemsNow(Ref ref) =>
    ref.watch(gatewayProvider) is GatewayConnected
    ? ref.watch(hiroProblemsProvider)
    : const [];
