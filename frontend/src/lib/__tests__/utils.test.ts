import { cn } from '../utils';

describe('cn', () => {
  it('lets the later class win a conflict', () => {
    expect(cn('px-2 py-1', 'px-4')).toBe('py-1 px-4');
    expect(cn('rounded-3xl', 'sm:rounded-xl', 'rounded-none')).toBe(
      'sm:rounded-xl rounded-none'
    );
  });

  it('keeps variants and arbitrary values apart', () => {
    expect(cn('w-10 sm:w-[22rem]', 'sm:w-[24rem]')).toBe('w-10 sm:w-[24rem]');
    expect(cn('bg-zinc-100', 'bg-(--panel-bg)')).toBe('bg-(--panel-bg)');
  });

  it('drops falsy parts', () => {
    expect(cn('a', false, null, undefined, 'b')).toBe('a b');
  });
});
