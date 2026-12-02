import '@testing-library/jest-dom/vitest'
import { cleanup, configure } from '@testing-library/react'
import { cloneElement, createElement, type ReactElement } from 'react'
import { afterEach, vi } from 'vitest'

afterEach(() => {
  cleanup()
})

// Many tests render the whole <App /> and wait for a panel with findBy*. The
// default wait is one second, and the first test in a cold worker can take
// longer than that to render, so those tests failed now and then on a busy
// machine. A longer ceiling costs nothing when a test passes: findBy* returns
// as soon as the element appears.
configure({ asyncUtilTimeout: 5000 })

// jsdom has no ResizeObserver, which Recharts' ResponsiveContainer needs. A no-op
// is enough: jsdom has no layout, so the chart renders at 0x0 either way.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= ResizeObserverStub

// jsdom has no layout, so ResponsiveContainer measures every chart as 0x0 and
// Recharts logs a "width(0) and height(0)" warning for each one: hundreds of
// lines that used to bury real failures. Give charts a fixed size in tests.
vi.mock('recharts', async (importOriginal) => {
  const actual = await importOriginal<typeof import('recharts')>()
  const size = { width: 800, height: 300 }
  return {
    ...actual,
    ResponsiveContainer: ({ children }: { children: ReactElement<typeof size> }) =>
      createElement('div', { style: size }, cloneElement(children, size)),
  }
})
