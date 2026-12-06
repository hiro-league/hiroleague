import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../application/auth/auth_notifier.dart';
import '../../../application/gateway/gateway_notifier.dart';
import '../../../application/gateway/gateway_state.dart';
import '../../../core/constants/app_strings.dart';

/// Shown when the gateway refused this device (removed in the admin, or unused
/// past its pass): the app has stopped retrying, and the only way back is to
/// pair again (Ground B phase 2). Before, it showed "Connecting…" for good.
/// The chats on this device stay.
class PairAgainBanner extends ConsumerWidget {
  const PairAgainBanner({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final state = ref.watch(gatewayProvider);
    if (state is! GatewayError) return const SizedBox.shrink();
    final cs = Theme.of(context).colorScheme;
    return Material(
      color: cs.errorContainer,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
        child: Row(
          children: [
            Icon(Icons.link_off_rounded, color: cs.onErrorContainer),
            const SizedBox(width: 12),
            Expanded(
              child: Text(
                AppStrings.pairAgainBody,
                style: TextStyle(color: cs.onErrorContainer),
              ),
            ),
            FilledButton(
              // The core refused this device already: nothing to tell it.
              onPressed: () =>
                  ref.read(authProvider.notifier).unpair(),
              child: const Text(AppStrings.pairAgainAction),
            ),
          ],
        ),
      ),
    );
  }
}
