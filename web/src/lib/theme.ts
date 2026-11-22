import { createContext, useContext } from 'react'

export type Theme = 'light' | 'dark'

export const THEME_KEY = 'repometry-theme'

/** The saved choice, else the system's. Storage can throw (private mode), so every read is guarded. */
export function initialTheme(): Theme {
  try {
    const saved = window.localStorage.getItem(THEME_KEY)
    if (saved === 'light' || saved === 'dark') return saved
  } catch {
    /* fall through to the system preference */
  }
  return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

export const ThemeContext = createContext<{ theme: Theme; setTheme: (t: Theme) => void }>({
  theme: 'light',
  setTheme: () => {},
})

export function useTheme() {
  return useContext(ThemeContext)
}

/** Colours SVG charts need as literal values, since they are drawn outside CSS. */
export function chartPalette(theme: Theme) {
  return theme === 'dark'
    ? {
        grid: 'rgba(147,197,253,0.08)',
        tick: '#7d8bb0',
        tooltipBg: 'rgba(10,20,44,0.96)',
        tooltipBorder: 'rgba(96,165,250,0.35)',
        tooltipText: '#e8eefc',
        primary: '#60a5fa',
        secondary: '#22d3ee',
        plot: 'rgba(255,255,255,0.02)',
      }
    : {
        grid: 'rgba(100,116,139,0.1)',
        tick: '#94a3b8',
        tooltipBg: 'rgba(255,255,255,0.95)',
        tooltipBorder: 'rgba(148,163,184,0.25)',
        tooltipText: '#1f2937',
        primary: '#6366f1',
        secondary: '#2dd4bf',
        plot: 'rgba(255,255,255,0.6)',
      }
}
