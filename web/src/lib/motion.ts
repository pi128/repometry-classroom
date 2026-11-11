import { type CSSProperties, useEffect, useState } from 'react'

/** True when the visitor's system asks for less motion. Missing matchMedia (jsdom) counts as no. */
export function prefersReducedMotion(): boolean {
  return window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
}

/**
 * A number that counts up from zero to `target` with an ease-out, restarting
 * whenever the target changes. Shows the final value at once under reduced motion.
 */
export function useCountUp(target: number, durationMs = 900): number {
  const [value, setValue] = useState(() => (prefersReducedMotion() ? target : 0))

  useEffect(() => {
    if (prefersReducedMotion()) {
      setValue(target)
      return
    }
    let frame = 0
    const start = performance.now()
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / durationMs)
      setValue(target * (1 - Math.pow(1 - t, 3)))
      if (t < 1) frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [target, durationMs])

  return value
}

/** Inline style that sets a panel's place in the entrance stagger. */
export function stagger(i: number): CSSProperties {
  return { '--i': i } as CSSProperties
}

/**
 * False for the first painted frame, then true. Lets a page paint its top half
 * first and build the sections below the fold a frame later, so opening a page
 * is two short frames instead of one long one that drops the animation.
 */
export function useAfterFirstPaint(): boolean {
  const [ready, setReady] = useState(false)
  useEffect(() => {
    // Passive effects run after the browser paints; a zero timer then lands in
    // the next task. Not requestAnimationFrame: it never fires in a background
    // tab or under jsdom, which would leave these sections missing for good.
    const id = setTimeout(() => setReady(true), 0)
    return () => clearTimeout(id)
  }, [])
  return ready
}
