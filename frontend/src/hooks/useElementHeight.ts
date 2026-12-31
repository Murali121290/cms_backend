import { useCallback, useEffect, useRef, useState } from 'react'

/** Height of an element, kept up to date (for stacking sticky bars: the second bar sticks under the first). */
export function useElementHeight<T extends HTMLElement>() {
  const [height, setHeight] = useState(0)
  const observer = useRef<ResizeObserver | null>(null)
  const ref = useCallback((el: T | null) => {
    observer.current?.disconnect()
    observer.current = null
    if (!el) return
    setHeight(el.getBoundingClientRect().height)
    if (typeof ResizeObserver === 'undefined') return
    observer.current = new ResizeObserver(() => setHeight(el.getBoundingClientRect().height))
    observer.current.observe(el)
  }, [])
  useEffect(() => () => observer.current?.disconnect(), [])
  return [ref, height] as const
}
