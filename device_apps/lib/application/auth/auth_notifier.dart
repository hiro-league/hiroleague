import 'package:riverpod_annotation/riverpod_annotation.dart';

import '../../core/errors/app_exception.dart';
import '../../data/local/database/app_database.dart';
import '../sync/resource_sync_version_store.dart';
import '../../data/repositories/auth_repository_impl.dart';
import 'auth_state.dart';

part 'auth_notifier.g.dart';

@riverpod
class AuthNotifier extends _$AuthNotifier {
  @override
  Future<AuthState> build() async {
    final repo = ref.watch(authRepositoryProvider);
    final identity = await repo.loadIdentity();
    if (identity?.attestation != null) {
      return AuthState.authenticated(identity!);
    }
    return const AuthState.unauthenticated();
  }

  /// Initiates the pairing handshake.
  Future<void> pair(
    String gatewayUrl,
    String pairingCode, {
    String? deviceName,
  }) async {
    state = const AsyncData(AuthState.pairing());
    try {
      final repo = ref.read(authRepositoryProvider);
      final identity = await repo.pairDevice(
        gatewayUrl: gatewayUrl,
        pairingCode: pairingCode,
        deviceName: deviceName,
      );
      state = AsyncData(AuthState.authenticated(identity));
    } on AppException catch (e) {
      state = AsyncData(AuthState.error(e.message));
    } catch (e) {
      state = AsyncData(AuthState.error(e.toString()));
    }
  }

  /// Removes the stored identity (Disconnect, or Pair again).
  ///
  /// [removeData]: the chats kept on this device are removed too; otherwise
  /// they stay (the person's choice, Ground B phase 2). Disconnect first asks
  /// the core to remove this device and closes the line
  /// ([GatewayNotifier.disconnectThisDevice]).
  Future<void> unpair({bool removeData = false}) async {
    final repo = ref.read(authRepositoryProvider);
    await repo.clearIdentity();
    await ref.read(resourceSyncVersionStoreProvider.notifier).clear();
    if (removeData) {
      await ref.read(appDatabaseProvider).clearAll();
    }
    state = const AsyncData(AuthState.unauthenticated());
  }
}
