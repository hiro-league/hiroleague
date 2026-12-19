// mockup (Https for the house names, phase 1): the steps that make each kind of device trust Hiro's certificate, and
// which kind this browser runs on.
export type DeviceKind = 'windows' | 'mac' | 'iphone' | 'android';

export interface DeviceStep {
  text?: string;
  /** Where to tap or click, in order, in the words the device shows. */
  path?: readonly string[];
  /** The step with the download button. */
  download?: boolean;
}

export const DEVICES: readonly { value: DeviceKind; label: string }[] = [
  { value: 'windows', label: 'Windows' },
  { value: 'mac', label: 'Mac' },
  { value: 'iphone', label: 'iPhone' },
  { value: 'android', label: 'Android' }
];

export const DEVICE_STEPS: Record<DeviceKind, readonly DeviceStep[]> = {
  windows: [
    { download: true },
    { text: 'Open the file, then:', path: ['Install Certificate', 'Current User', 'Next'] },
    {
      text: 'Pick where it goes:',
      path: ['Place all certificates in the following store', 'Browse', 'Trusted Root Certification Authorities', 'OK']
    },
    { text: 'Finish:', path: ['Next', 'Finish', 'Yes'] }
  ],
  mac: [
    { download: true },
    { text: 'Open the file. Keychain Access opens.' },
    { text: 'Double-click Hiro League in the list, then:', path: ['Trust', 'When using this certificate', 'Always Trust'] },
    { text: "Close the window and type your Mac's password." }
  ],
  iphone: [
    { text: 'In Safari, download it and tap Allow.', download: true },
    { text: 'Open Settings:', path: ['Profile Downloaded', 'Install'] },
    { text: 'In Settings again:', path: ['General', 'About', 'Certificate Trust Settings'] },
    { text: 'Turn on Hiro League, then tap Continue.' }
  ],
  android: [
    { download: true },
    {
      // The file can't be installed by opening it: Android sends the person to Settings (seen on a real phone)
      text: 'Don’t open the file. Open Settings and search for “CA certificate”, or go to:',
      path: ['Security & privacy', 'More security settings', 'Encryption & credentials', 'Install a certificate', 'CA certificate']
    },
    { text: 'Tap Install anyway, enter your PIN, and pick hiro.crt.' },
    { text: 'Android now says “Network may be monitored”. That is this certificate.' }
  ]
};

/** The kinds not proven to respect the certificate's limit to the house's own names: their steps carry a plain warning
 * (Michel's decision). Chrome on Windows and on Android respect it, and so does the Mac's own certificate check. */
export const LIMIT_WARNING: Partial<Record<DeviceKind, string>> = {
  iphone: 'If someone copied the certificate’s key from the computer Hiro runs on, they could fake other websites to this iPhone.'
};

/** The kind of device this browser runs on; Windows when it can't be told. An iPad counts as an iPhone (it calls
 * itself a Mac, but it has a touch screen). */
export function deviceOf(userAgent: string, touchPoints = 0): DeviceKind {
  if (/android/i.test(userAgent)) return 'android';
  if (/iphone|ipad|ipod/i.test(userAgent)) return 'iphone';
  if (/macintosh|mac os x/i.test(userAgent)) return touchPoints > 1 ? 'iphone' : 'mac';
  return 'windows';
}
