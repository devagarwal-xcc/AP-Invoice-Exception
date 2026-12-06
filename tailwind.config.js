/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      // Mirrors the CSS variables in src/index.css (hex here so Tailwind opacity modifiers work)
      colors: {
        canvas: '#FAFAFB',
        sidebar: '#F5F5F7',
        surface: '#FFFFFF',
        subtle: '#F1F2F6',
        line: '#E6E7EC',
        'line-strong': '#D6D8E0',
        ink: '#0E0F14',
        body: '#3A3D4A',
        muted: '#6B6F80',
        label: '#8A8E9E',
        primary: {
          DEFAULT: '#2F5BEA',
          hover: '#2449C9',
          soft: '#EEF2FF',
          'soft-border': '#C9D5FB',
        },
        ok: { bg: '#E8F7EF', fg: '#15803D' },
        warn: { bg: '#FFF4E0', fg: '#B45309' },
        info: { bg: '#EEF2FF', fg: '#2F5BEA' },
        bad: { bg: '#FDECEC', fg: '#C2312F' },
        neutral: { bg: '#F1F2F6', fg: '#555A6B' },
      },
      fontFamily: {
        display: ['Raleway', 'Inter', 'system-ui', 'sans-serif'],
        sans: ['Inter', 'system-ui', 'sans-serif'],
        mono: ['"JetBrains Mono"', '"IBM Plex Mono"', 'ui-monospace', 'monospace'],
      },
      borderRadius: { card: '12px', ctl: '10px' },
      boxShadow: {
        card: '0 1px 2px rgba(16,24,40,0.04), 0 1px 3px rgba(16,24,40,0.06)',
        pop: '0 8px 24px rgba(16,24,40,0.10), 0 2px 6px rgba(16,24,40,0.06)',
      },
    },
  },
  plugins: [],
};
