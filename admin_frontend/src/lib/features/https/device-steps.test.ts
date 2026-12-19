import { describe, expect, it } from 'vitest';
import { DEVICE_STEPS, DEVICES, deviceOf } from './device-steps';

const MAC = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Version/18.0 Safari/605.1.15';

describe('deviceOf', () => {
  it('names each kind of device from its browser', () => {
    expect(deviceOf('Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/159.0')).toBe('windows');
    expect(deviceOf(MAC)).toBe('mac');
    expect(deviceOf('Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Safari/604.1')).toBe('iphone');
    expect(deviceOf('Mozilla/5.0 (Linux; Android 16; Pixel 9) Chrome/159.0 Mobile')).toBe('android');
  });

  it('takes an iPad, which calls itself a Mac, as an iPhone', () => {
    expect(deviceOf(MAC, 5)).toBe('iphone');
  });
});

describe('DEVICE_STEPS', () => {
  it('starts every device with the one download', () => {
    for (const { value } of DEVICES) {
      expect(DEVICE_STEPS[value].map((s) => s.download ?? false)).toEqual([true, false, false, false]);
    }
  });
});
