export function labReady(): boolean;
export function makeFake(out: string, args?: string[]): Promise<void>;
export interface LabServer {
  httpPort: number;
  close(): Promise<void>;
}
export function startLab(opts: { episodes: string; httpPort?: number; siteApi?: Record<string, string>; log?: boolean }): Promise<LabServer>;
