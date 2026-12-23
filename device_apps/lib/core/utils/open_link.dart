/// Opens a link of a message where the phone opens links: the browser, or the
/// app the address belongs to.
library;

import 'package:url_launcher/url_launcher.dart';

import 'logger.dart';

final _log = Logger.get('OpenLink');

Future<void> openLink(String address) async {
  final uri = Uri.tryParse(address);
  if (uri == null || !(uri.isScheme('https') || uri.isScheme('http'))) return;
  var opened = false;
  String? error;
  try {
    opened = await launchUrl(uri, mode: LaunchMode.externalApplication);
  } catch (e) {
    error = e.runtimeType.toString();
  }
  // Never the address: it is what the person talks about
  if (!opened) {
    _log.warning('⚠️ Link not opened — nothing here opens it', fields: {'error': error});
  }
}
