import { useEffect, useState } from 'react'

import { readingState } from '../api/client'

// True while any data read has waited longer than `after` ms. Quick answers never flash a loading state.
export function useReading(after = 300) {
  const [shown, setShown] = useState(false)
  useEffect(() => {
    let timer: number | undefined
    const update = (count: number) => {
      window.clearTimeout(timer)
      if (count > 0) timer = window.setTimeout(() => setShown(true), after)
      else setShown(false)
    }
    update(readingState.count())
    const stop = readingState.subscribe(update)
    return () => {
      stop()
      window.clearTimeout(timer)
    }
  }, [after])
  return shown
}
