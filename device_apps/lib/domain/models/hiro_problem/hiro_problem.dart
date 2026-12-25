/// Something wrong with Hiro now, as the core says it (`problems.list`): an AI
/// limit is close or used, a part of the core is down.
class HiroProblem {
  const HiroProblem({
    required this.id,
    required this.title,
    required this.fix,
    required this.stopped,
  });

  final String id;

  /// What is wrong, in a few words.
  final String title;

  /// Why, and what helps; empty when there is nothing to add.
  final String fix;

  /// Something doesn't work now; else it still works, and needs a look.
  final bool stopped;

  String get words => fix.isEmpty ? '$title.' : '$title. $fix';

  static HiroProblem? tryParse(Object? json) {
    if (json is! Map) return null;
    final id = json['id'];
    final title = json['title'];
    if (id is! String || title is! String) return null;
    final fix = json['fix'];
    return HiroProblem(
      id: id,
      title: title,
      fix: fix is String ? fix : '',
      stopped: json['tone'] == 'error',
    );
  }
}
