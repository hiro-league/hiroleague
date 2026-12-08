import { describe, expect, it } from 'vitest';
import { dailyLimitProblem, dailyLimitWarning } from './daily-limit';

describe('daily limit', () => {
  it('needs a value above $0', () => {
    expect(dailyLimitProblem(1)).toBeNull();
    expect(dailyLimitProblem(0.25)).toBeNull();
    expect(dailyLimitProblem(0)).not.toBeNull();
    expect(dailyLimitProblem(null)).not.toBeNull();
    expect(dailyLimitProblem(undefined)).not.toBeNull();
    expect(dailyLimitProblem(Number.NaN)).not.toBeNull();
  });

  it('questions a limit above $20 a day', () => {
    expect(dailyLimitWarning(20)).toBeNull();
    expect(dailyLimitWarning(20.5)).toContain('$20');
    expect(dailyLimitWarning(null)).toBeNull();
  });
});
