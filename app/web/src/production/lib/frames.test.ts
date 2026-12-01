import { describe, expect, it } from 'vitest';
import { snapToFrame, stepFrame } from './frames';

describe('snapToFrame', () => {
  it('moves a time to the nearest whole frame of the clip', () => {
    expect(snapToFrame(3.27, 10, 10)).toBeCloseTo(3.3, 6);
    expect(snapToFrame(3.24, 10, 10)).toBeCloseTo(3.2, 6);
  });

  it('keeps the time inside the clip', () => {
    expect(snapToFrame(-0.2, 10, 10)).toBe(0);
    expect(snapToFrame(10.4, 10, 10)).toBe(10);
  });

  it('leaves the time alone when the frame rate is unknown', () => {
    expect(snapToFrame(3.27, null, 10)).toBe(3.27);
  });
});

describe('stepFrame', () => {
  it('moves one frame forward or back from the current frame', () => {
    expect(stepFrame(3.3, 1, 10, 10)).toBeCloseTo(3.4, 6);
    expect(stepFrame(3.3, -1, 10, 10)).toBeCloseTo(3.2, 6);
  });

  it('starts from the nearest frame when the time is between frames', () => {
    expect(stepFrame(3.27, 1, 10, 10)).toBeCloseTo(3.4, 6);
  });

  it('stops at the clip ends', () => {
    expect(stepFrame(0, -1, 10, 10)).toBe(0);
    expect(stepFrame(10, 1, 10, 10)).toBe(10);
  });

  it('does not move when the frame rate is unknown', () => {
    expect(stepFrame(3.3, 1, null, 10)).toBe(3.3);
  });
});
