import { describe, expect, it } from 'vitest';
import { regexGroupNames } from './StageSettings';

describe('regexGroupNames', () => {
  it('lists the named parts in the order written, once each', () => {
    expect(regexGroupNames('(?P<session_date>\\d{4})_(?P<weekday>[A-Za-z]+)-class(?P<session_date>x)?')).toEqual(['session_date', 'weekday']);
  });

  it('accepts JavaScript-style names and ignores plain groups and lookarounds', () => {
    expect(regexGroupNames('(?<class>[^/]+)(?:x)(a)(?=b)(?<!c)')).toEqual(['class']);
  });

  it('is empty for a pattern with no named parts', () => {
    expect(regexGroupNames('\\d{4}')).toEqual([]);
  });
});
