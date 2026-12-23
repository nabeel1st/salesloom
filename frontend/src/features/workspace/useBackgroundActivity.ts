import { useCallback, useEffect, useRef, useState } from 'react';
import { fetchCrawlStatus } from '../../api/discoveryApi';
import { fetchSuggestions } from '../../api/knowledgeApi';
import { fetchRunningProposalJobs, type RunningProposalJob } from '../../api/proposalApi';

/**
 * Work that goes on in the background, watched from every page: running proposal jobs (sidebar badge, strips on
 * the Qualification and Proposals pages) and, for admins, company knowledge requests waiting for review.
 * Jobs run on the server, so leaving a page never stops them; this keeps them visible wherever you are.
 */

const FAST_MS = 4000;   // while a proposal job runs
const SLOW_MS = 15000;  // otherwise

export interface BackgroundActivity {
  proposalJobs: RunningProposalJob[];
  pendingRequests: number;
  /** A portal sweep / a qualification is running on the server. */
  sweepRunning: boolean;
  qualifyRunning: boolean;
  /** Re-reads now (after starting a job, approving a request, ...). */
  refresh: () => void;
}

export function useBackgroundActivity({ isAdmin, onProposalFinished }: {
  isAdmin: boolean;
  /** A proposal job that was running is no longer listed: it finished (or failed). */
  onProposalFinished?: (job: RunningProposalJob) => void;
}): BackgroundActivity {
  const [proposalJobs, setProposalJobs] = useState<RunningProposalJob[]>([]);
  const [pendingRequests, setPendingRequests] = useState(0);
  const [discovery, setDiscovery] = useState({ sweep: false, qualify: false });
  const [tick, setTick] = useState(0);
  const previous = useRef<RunningProposalJob[]>([]);
  const finished = useRef(onProposalFinished);
  finished.current = onProposalFinished;

  const refresh = useCallback(() => setTick((t) => t + 1), []);

  useEffect(() => {
    let alive = true;
    const poll = async () => {
      const [jobs, requests, crawl] = await Promise.all([
        fetchRunningProposalJobs().catch(() => null),
        isAdmin ? fetchSuggestions('pending').catch(() => null) : Promise.resolve(null),
        fetchCrawlStatus().catch(() => null),
      ]);
      if (!alive) return;
      if (crawl) {
        setDiscovery({ sweep: crawl.crawl_job?.status === 'running', qualify: crawl.promote_job?.status === 'running' });
      }
      if (jobs) {
        const running = new Set(jobs.map((j) => j.rfp_id));
        previous.current.filter((j) => !running.has(j.rfp_id)).forEach((j) => finished.current?.(j));
        previous.current = jobs;
        setProposalJobs(jobs);
      }
      if (requests) setPendingRequests(requests.length);
    };
    void poll();
    const busy = proposalJobs.length > 0 || discovery.sweep || discovery.qualify;
    const timer = window.setInterval(() => void poll(), busy ? FAST_MS : SLOW_MS);
    return () => { alive = false; window.clearInterval(timer); };
  }, [isAdmin, tick, proposalJobs.length > 0 || discovery.sweep || discovery.qualify]); // eslint-disable-line react-hooks/exhaustive-deps

  return { proposalJobs, pendingRequests, sweepRunning: discovery.sweep, qualifyRunning: discovery.qualify, refresh };
}
