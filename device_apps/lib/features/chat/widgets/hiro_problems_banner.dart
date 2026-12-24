import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../application/gateway/gateway_notifier.dart';
import '../../../application/problems/hiro_problems_notifier.dart';
import '../../../domain/models/hiro_problem/hiro_problem.dart';

/// What is wrong with Hiro now (an AI limit is close, a part is down), for the
/// owner: a warning on the page, never a message of Hiro's. It goes by itself
/// when the problem ends.
class HiroProblemsBanner extends ConsumerStatefulWidget {
  const HiroProblemsBanner({super.key});

  @override
  ConsumerState<HiroProblemsBanner> createState() => _HiroProblemsBannerState();
}

class _HiroProblemsBannerState extends ConsumerState<HiroProblemsBanner> {
  // The core says when a part or a limit changes. What nothing says (a limit
  // used up, midnight, which ends it) is found by asking now and then.
  static const _every = Duration(minutes: 5);

  late final Timer _timer = Timer.periodic(_every, (_) => _readAgain());

  @override
  void initState() {
    super.initState();
    _timer; // starts it
    WidgetsBinding.instance.addPostFrameCallback((_) => _readAgain());
  }

  @override
  void dispose() {
    _timer.cancel();
    super.dispose();
  }

  void _readAgain() {
    final app = WidgetsBinding.instance.lifecycleState;
    if (!mounted || (app != null && app != AppLifecycleState.resumed)) return;
    unawaited(
      ref
          .read(gatewayProvider.notifier)
          .revalidateResourcesIfStale(const ['problems']),
    );
  }

  @override
  Widget build(BuildContext context) {
    final problems = ref.watch(hiroProblemsNowProvider);
    if (problems.isEmpty) return const SizedBox.shrink();
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        for (final problem in problems)
          _Line(key: ValueKey(problem.id), problem: problem),
      ],
    );
  }
}

class _Line extends StatelessWidget {
  const _Line({super.key, required this.problem});

  final HiroProblem problem;

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    // Amber over the page, as the admin's warnings: no role of the theme's
    // colours is one
    final amber = Theme.of(context).brightness == Brightness.dark
        ? Colors.amber
        : Colors.amber.shade900;
    final (background, ink, icon) = problem.stopped
        ? (cs.errorContainer, cs.onErrorContainer, cs.onErrorContainer)
        : (
            Color.alphaBlend(Colors.amber.withValues(alpha: 0.18), cs.surface),
            cs.onSurface,
            amber,
          );
    return Material(
      color: background,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
        child: Row(
          children: [
            Icon(Icons.warning_amber_rounded, color: icon),
            const SizedBox(width: 12),
            Expanded(child: Text(problem.words, style: TextStyle(color: ink))),
          ],
        ),
      ),
    );
  }
}
