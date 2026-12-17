export type GatewayLogLevel = 'INFO' | 'WARN' | 'ERROR' | 'DEBUG';

export type GatewayLogCategory =
  | 'gateway'
  | 'model'
  | 'agent'
  | 'chat'
  | 'system'
  | 'noise';

export interface SystemResourceSnapshot {
  device: string;
  cpu_cores: number;
  gpu_name?: string | null;
  process_rss_mb: number;
  process_cpu_time_s: number;
  process_threads: number;
  host_ram_total_gb: number;
  host_ram_available_gb: number;
  host_ram_used_pct: number;
}

export interface GatewayLogEntry {
  id: string;
  timestamp: string;
  level: GatewayLogLevel;
  subsystem: string;
  category: GatewayLogCategory;
  summary: string;
  details?: string;
  raw?: string;
}
