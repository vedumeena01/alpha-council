import type {
  DashboardSnapshot,
  SourceQueryMode,
  SymbolChartPayload,
} from '../types/dashboard';
import type { MethodView } from '../types/method';
import type { DhanView } from '../types/dhan';
import type { MomentumAccount } from '../types/momentum';

const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? '';
const DEFAULT_TIMEOUT_MS = 8000;
const RETRY_DELAYS_MS = [300, 900];

export interface ApiResult<T> {
  data: T;
  latencyMs: number;
}

export class ApiClientError extends Error {
  readonly status?: number;
  readonly errorType?: string;
  readonly isTimeout: boolean;
  readonly isRetryable: boolean;
  readonly isInvalidJson: boolean;

  constructor(
    message: string,
    options?: {
      status?: number;
      errorType?: string;
      isTimeout?: boolean;
      isRetryable?: boolean;
      isInvalidJson?: boolean;
    }
  ) {
    super(message);
    this.name = 'ApiClientError';
    this.status = options?.status;
    this.errorType = options?.errorType;
    this.isTimeout = options?.isTimeout ?? false;
    this.isRetryable = options?.isRetryable ?? false;
    this.isInvalidJson = options?.isInvalidJson ?? false;
  }
}

function makeAbortError(): Error {
  const err = new Error('The operation was aborted.');
  err.name = 'AbortError';
  return err;
}

function sleepWithSignal(ms: number, signal?: AbortSignal): Promise<void> {
  if (signal?.aborted) {
    return Promise.reject(makeAbortError());
  }
  return new Promise((resolve, reject) => {
    const timer = window.setTimeout(() => {
      signal?.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      window.clearTimeout(timer);
      reject(makeAbortError());
    };
    signal?.addEventListener('abort', onAbort, { once: true });
  });
}

async function fetchJsonOnce<T>(
  url: string,
  timeoutMs: number,
  callerSignal?: AbortSignal
): Promise<ApiResult<T>> {
  if (callerSignal?.aborted) {
    throw makeAbortError();
  }

  const attemptController = new AbortController();
  let timedOut = false;

  const onCallerAbort = () => attemptController.abort();
  callerSignal?.addEventListener('abort', onCallerAbort, { once: true });

  const timeoutHandle = window.setTimeout(() => {
    timedOut = true;
    attemptController.abort();
  }, timeoutMs);

  const startedAt = performance.now();
  try {
    const response = await fetch(`${API_BASE}${url}`, {
      method: 'GET',
      cache: 'no-store',
      headers: {
        Accept: 'application/json',
        'Cache-Control': 'no-store',
      },
      signal: attemptController.signal,
    });

    const rawText = await response.text();
    const latencyMs = Math.max(1, Math.round(performance.now() - startedAt));

    if (!response.ok) {
      let detail = response.statusText || `HTTP ${response.status}`;
      let errorType: string | undefined;
      try {
        const parsedErr = JSON.parse(rawText) as { detail?: string; error_type?: string };
        if (parsedErr && typeof parsedErr.detail === 'string' && parsedErr.detail) {
          detail = parsedErr.detail;
        }
        if (parsedErr && typeof parsedErr.error_type === 'string') {
          errorType = parsedErr.error_type;
        }
      } catch {
        if (rawText.trim()) {
          detail = rawText.trim().slice(0, 180);
        }
      }
      const isRetryable =
        response.status >= 500 || response.status === 408 || response.status === 429;
      throw new ApiClientError(`API ${response.status}: ${detail}`, {
        status: response.status,
        errorType,
        isRetryable,
      });
    }

    try {
      const data = JSON.parse(rawText) as T;
      return { data, latencyMs };
    } catch {
      throw new ApiClientError('Invalid JSON payload received from API server', {
        status: response.status,
        isInvalidJson: true,
        isRetryable: true,
      });
    }
  } catch (err) {
    if (timedOut) {
      throw new ApiClientError(`Request timed out after ${timeoutMs}ms`, {
        isTimeout: true,
        isRetryable: true,
      });
    }
    if ((err as Error).name === 'AbortError' || callerSignal?.aborted) {
      throw makeAbortError();
    }
    if (err instanceof ApiClientError) {
      throw err;
    }
    throw new ApiClientError(
      (err as Error).message || 'Network error reaching telemetry API',
      { isRetryable: true }
    );
  } finally {
    window.clearTimeout(timeoutHandle);
    callerSignal?.removeEventListener('abort', onCallerAbort);
  }
}

async function fetchJsonWithRetry<T>(
  url: string,
  options?: { signal?: AbortSignal; timeoutMs?: number; maxRetries?: number }
): Promise<ApiResult<T>> {
  const timeoutMs = options?.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  const maxRetries = options?.maxRetries ?? RETRY_DELAYS_MS.length;

  let lastError: unknown;
  for (let attempt = 0; attempt <= maxRetries; attempt++) {
    try {
      return await fetchJsonOnce<T>(url, timeoutMs, options?.signal);
    } catch (err) {
      if ((err as Error).name === 'AbortError') {
        throw err;
      }
      lastError = err;
      const retryable = err instanceof ApiClientError ? err.isRetryable : true;
      if (!retryable || attempt >= maxRetries) {
        throw err;
      }
      const delay = RETRY_DELAYS_MS[Math.min(attempt, RETRY_DELAYS_MS.length - 1)];
      await sleepWithSignal(delay, options?.signal);
    }
  }
  throw lastError;
}

export function fetchDashboardSnapshot(
  source: SourceQueryMode,
  signal?: AbortSignal
): Promise<ApiResult<DashboardSnapshot>> {
  return fetchJsonWithRetry<DashboardSnapshot>(
    `/api/dashboard?source=${encodeURIComponent(source)}`,
    { signal }
  );
}

export function fetchMomentum(signal?: AbortSignal): Promise<ApiResult<MomentumAccount>> {
  return fetchJsonWithRetry<MomentumAccount>('/api/momentum', { signal });
}

export function fetchDhan(signal?: AbortSignal): Promise<ApiResult<DhanView>> {
  return fetchJsonWithRetry<DhanView>('/api/dhan', { signal });
}

export function fetchMethod(signal?: AbortSignal): Promise<ApiResult<MethodView>> {
  return fetchJsonWithRetry<MethodView>('/api/method', { signal });
}

export function fetchSymbolChart(
  symbol: string,
  source: SourceQueryMode,
  signal?: AbortSignal,
  revision?: string | null
): Promise<ApiResult<SymbolChartPayload>> {
  const revQuery = revision ? `&revision=${encodeURIComponent(revision)}` : '';
  return fetchJsonWithRetry<SymbolChartPayload>(
    `/api/charts/${encodeURIComponent(symbol)}?source=${encodeURIComponent(source)}${revQuery}`,
    { signal }
  );
}
