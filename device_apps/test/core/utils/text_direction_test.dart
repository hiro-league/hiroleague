// Each message in the direction it is written in (Ground B phase 3).

import 'package:device_apps/core/utils/text_direction.dart';
import 'package:flutter/painting.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('Arabic reads right to left, English left to right', () {
    expect(textDirectionOf('مرحبا يا هيرو'), TextDirection.rtl);
    expect(textDirectionOf('Hello Hiro'), TextDirection.ltr);
  });

  test('the first letter decides a mixed message', () {
    expect(textDirectionOf('هيرو, remind me at 5'), TextDirection.rtl);
    expect(textDirectionOf('Remind me: موعد الطبيب'), TextDirection.ltr);
  });

  test('digits, emoji and marks before the first letter are skipped', () {
    expect(textDirectionOf('12:30 — 😀 «مرحبا»'), TextDirection.rtl);
    expect(textDirectionOf('  \n42 ok'), TextDirection.ltr);
  });

  test('text with no letter takes the app\'s direction', () {
    expect(textDirectionOf('😀 12', fallback: TextDirection.rtl), TextDirection.rtl);
    expect(textDirectionOf(''), TextDirection.ltr);
  });

  test('Hebrew and Persian read right to left too', () {
    expect(textDirectionOf('שלום'), TextDirection.rtl);
    expect(textDirectionOf('سلام دوست من'), TextDirection.rtl);
  });
}
