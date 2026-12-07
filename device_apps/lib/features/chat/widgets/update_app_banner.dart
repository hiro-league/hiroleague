import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../application/gateway/gateway_notifier.dart';
import '../../../application/gateway/gateway_state.dart';
import '../../../core/constants/app_strings.dart';
import '../../../platform/app/reload_app.dart';

/// Shown when the core refused this app as older than the oldest it talks to
/// (Ground B phase 3): the app has stopped retrying until it is updated. The
/// web version updates by reloading; a phone's app by installing the new
/// build. Before, a change to the message format would have cut the phone off
/// with no word.
class UpdateAppBanner extends ConsumerWidget {
  const UpdateAppBanner({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final state = ref.watch(gatewayProvider);
    if (state is! GatewayUpdateApp) return const SizedBox.shrink();
    final cs = Theme.of(context).colorScheme;
    return Material(
      color: cs.errorContainer,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
        child: Row(
          children: [
            Icon(Icons.system_update_rounded, color: cs.onErrorContainer),
            const SizedBox(width: 12),
            Expanded(
              child: Text(
                AppStrings.updateAppBody,
                style: TextStyle(color: cs.onErrorContainer),
              ),
            ),
            if (canReloadApp)
              FilledButton(
                onPressed: reloadApp,
                child: const Text(AppStrings.updateAppAction),
              ),
          ],
        ),
      ),
    );
  }
}
