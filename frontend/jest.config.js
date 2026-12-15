/**
 * Jest config — uses Next's preset to share the project's webpack/babel
 * pipeline. Only covers the `src/` tree; everything else (pages, generated
 * types) is ignored.
 */

const nextJest = require('next/jest');

const createJestConfig = nextJest({ dir: './' });

/**
 * Packages published only as ES modules. next/jest leaves node_modules
 * untransformed, so these have to be let through for component tests.
 */
const ESM_PACKAGES = [
  'next-intl',
  'use-intl',
  'intl-messageformat',
  '@formatjs',
  '@schummar/icu-type-parser',
];

const config = createJestConfig({
  testEnvironment: 'jsdom',
  moduleNameMapper: {
    '^@/(.*)$': '<rootDir>/src/$1',
  },
  testMatch: ['<rootDir>/src/**/*.test.ts', '<rootDir>/src/**/*.test.tsx'],
  setupFiles: ['<rootDir>/src/test/setup.ts'],
  collectCoverageFrom: [
    'src/**/*.{ts,tsx}',
    '!src/**/*.d.ts',
    '!src/types/generated/**',
    '!src/test/**',
  ],
  // Ratchets, a little below the current numbers: raise them as coverage
  // grows, never lower them. Pure logic in src/lib/ is held to a higher bar;
  // "global" covers everything else (components and pages that render the
  // map), since Jest leaves files with their own threshold out of it.
  coverageThreshold: {
    './src/lib/': { statements: 52, branches: 45, functions: 47, lines: 53 },
    global: { statements: 5, branches: 5, functions: 6, lines: 5 },
  },
});

module.exports = async () => {
  const resolved = await config();
  return {
    ...resolved,
    transformIgnorePatterns: [
      `/node_modules/(?!(${ESM_PACKAGES.join('|')})/)`,
      ...resolved.transformIgnorePatterns.filter(
        (pattern) => !pattern.includes('node_modules')
      ),
    ],
  };
};
