import 'package:web/web.dart' as web;

/// The web version updates by reloading: the core serves the new build.
const bool canReloadApp = true;

void reloadApp() => web.window.location.reload();
