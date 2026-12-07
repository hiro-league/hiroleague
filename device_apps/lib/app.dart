import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_localizations/flutter_localizations.dart';

import 'application/gateway/gateway_notifier.dart';
import 'config/router/app_router.dart';
import 'core/constants/app_strings.dart';
import 'core/ui/theme/app_theme.dart';

class HiroApp extends ConsumerStatefulWidget {
  const HiroApp({super.key});

  @override
  ConsumerState<HiroApp> createState() => _HiroAppState();
}

class _HiroAppState extends ConsumerState<HiroApp> {
  // Back to the front (a tab shown again, a phone woken): the line is checked
  // and a dropped one comes back at once (Ground B phase 2).
  late final AppLifecycleListener _lifecycle = AppLifecycleListener(
    onResume: () => ref.read(gatewayProvider.notifier).onResumed(),
  );

  @override
  void initState() {
    super.initState();
    _lifecycle; // made now, so it listens from the start
  }

  @override
  void dispose() {
    _lifecycle.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final router = ref.watch(appRouterProvider);
    return MaterialApp.router(
      title: AppStrings.appName,
      theme: AppTheme.light,
      darkTheme: AppTheme.dark,
      // Theme mode will be driven by SettingsRepository in Settings phase.
      themeMode: ThemeMode.system,
      routerConfig: router,
      debugShowCheckedModeBanner: false,
      // English and Arabic: a phone set to Arabic lays the app out right to
      // left, and Flutter's own words (menus, dates) come in Arabic; the app's
      // own words stay English (Ground B phase 3).
      supportedLocales: const [Locale('en'), Locale('ar')],
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
    );
  }
}
