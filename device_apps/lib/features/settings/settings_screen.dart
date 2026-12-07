import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../application/auth/auth_notifier.dart';
import '../../application/gateway/gateway_notifier.dart';
import '../../core/constants/app_strings.dart';
import '../../core/constants/route_names.dart';

class SettingsScreen extends ConsumerWidget {
  const SettingsScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return Scaffold(
      appBar: AppBar(title: const Text(AppStrings.navSettings)),
      body: ListView(
        children: [
          ListTile(
            leading: const Icon(Icons.article_outlined),
            title: const Text(AppStrings.navAppLogs),
            subtitle: const Text(AppStrings.appLogsSubtitle),
            onTap: () => context.push(RouteNames.appLogs),
          ),
          const Divider(height: 1),
          const ListTile(
            leading: Icon(Icons.record_voice_over_rounded),
            title: Text(AppStrings.voiceRepliesTitle),
            subtitle: Text(AppStrings.voiceRepliesPerChatSubtitle),
          ),
          const Divider(height: 1),
          _DisconnectTile(ref: ref),
        ],
      ),
    );
  }
}

class _DisconnectTile extends StatelessWidget {
  const _DisconnectTile({required this.ref});

  final WidgetRef ref;

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    return ListTile(
      leading: Icon(Icons.logout_rounded, color: cs.error),
      title: Text(
        AppStrings.disconnectFromGateway,
        style: TextStyle(color: cs.error),
      ),
      onTap: () => _confirmDisconnect(context),
    );
  }

  // The person chooses whether their chats stay on this device (Ground B
  // phase 2): null = cancelled, false = keep them, true = remove them.
  Future<void> _confirmDisconnect(BuildContext context) async {
    final removeChats = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text(AppStrings.disconnectConfirmTitle),
        content: const Text(AppStrings.disconnectConfirmBody),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(),
            child: const Text(AppStrings.cancel),
          ),
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text(AppStrings.disconnectKeepChats),
          ),
          FilledButton(
            onPressed: () => Navigator.of(ctx).pop(true),
            style: FilledButton.styleFrom(
              backgroundColor: Theme.of(ctx).colorScheme.error,
              foregroundColor: Theme.of(ctx).colorScheme.onError,
            ),
            child: const Text(AppStrings.disconnectRemoveChats),
          ),
        ],
      ),
    );

    if (removeChats != null) {
      await ref.read(gatewayProvider.notifier).disconnectThisDevice();
      await ref.read(authProvider.notifier).unpair(removeData: removeChats);
    }
  }
}
