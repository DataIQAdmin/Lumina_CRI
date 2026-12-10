import { api } from './client'
import type { MatchJob } from './types'

const EVERY_MS = 3000

// Matching runs in the background (backend matching/jobs.py). This waits for the running job to finish, asking the
// server every few seconds. alive() returning false (the screen closed) stops asking; null comes back then.
export async function waitForMatching(alive: () => boolean = () => true): Promise<MatchJob | null> {
  for (;;) {
    if (!alive()) return null
    const { job } = await api.matchJob()
    if (!job || job.status !== 'running') return job
    await new Promise((resolve) => setTimeout(resolve, EVERY_MS))
  }
}

// The toast text for a finished job.
export function matchingDone(job: MatchJob | null): { tone: 'success' | 'error'; text: string } {
  if (!job) return { tone: 'error', text: 'Could not find the matching run.' }
  if (job.status === 'failed') return { tone: 'error', text: job.error || 'Matching failed. Try again.' }
  const s = job.summary
  const fmt = (v?: number) => (v ?? 0).toLocaleString('en-IN')
  return {
    tone: 'success',
    text: `Matching done: ${fmt(s.profiles)} profiles, ${fmt(s.people)} people, ${fmt((s.review ?? 0) + (s.conflicts ?? 0))} to review.`,
  }
}
