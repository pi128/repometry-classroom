import { useCallback, useEffect, useState } from 'react'
import type { ReactNode } from 'react'

import { THEME_KEY, ThemeContext, initialTheme } from '../lib/theme'
import type { Theme } from '../lib/theme'

export default function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, set] = useState<Theme>(initialTheme)

  useEffect(() => {
    document.documentElement.dataset.theme = theme
  }, [theme])

  const setTheme = useCallback((t: Theme) => {
    set(t)
    try {
      window.localStorage.setItem(THEME_KEY, t)
    } catch {
      /* the choice still applies for this visit */
    }
  }, [])

  return <ThemeContext.Provider value={{ theme, setTheme }}>{children}</ThemeContext.Provider>
}
