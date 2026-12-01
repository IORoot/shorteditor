import type { StageStep } from '../../shared/lib/types';

export type { StageStep, StageInfo } from '../../shared/lib/types';

export interface UsageItem {
  kind: 'batch' | 'watch';
  id: number;
  name: string;
  status: string | null;
  at: string | null;
}

export interface OffImpact {
  watches: number;
  waitingBatches: number;
}

export interface PipelineSummary {
  id: number;
  name: string;
  description: string;
  enabled: boolean;
  stageCount: number;
  maxSeconds: number | null;
  maxSizeMb: number | null;
  usedBy: number;
  updatedAt: string;
  steps: StageStep[];
}

export interface Pipeline {
  id: number;
  name: string;
  description: string;
  enabled: boolean;
  steps: StageStep[];
  createdAt: string;
  updatedAt: string;
}

export interface PipelineDetail extends Pipeline {
  usedBy: UsageItem[];
  recentBatches: UsageItem[];
}

export interface PipelineSave {
  name: string;
  description: string;
  steps: StageStep[];
}
