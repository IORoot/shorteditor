import { HttpClient } from '../../shared/lib/http';
import type { Shape, TextLayer } from '../../shared/drawing/draw';
import type { GridSettings } from '../grid';

export interface FinishedVideo {
  id: number;
  name: string;
  src: string;
}

const BASE = '/api/templates';

export interface TemplateSummary {
  id: number;
  name: string;
  shape: Shape;
}

export interface TemplateDetail extends TemplateSummary {
  layers: TextLayer[];
  grid?: GridSettings;
}

export interface TemplateSave {
  name: string;
  shape: Shape;
  layers: TextLayer[];
  grid: GridSettings;
}

export class TemplatesApi extends HttpClient {
  list(): Promise<TemplateSummary[]> {
    return this.request<TemplateSummary[]>(BASE);
  }

  get(id: number): Promise<TemplateDetail> {
    return this.request<TemplateDetail>(`${BASE}/${id}`);
  }

  create(body: { name: string; shape: Shape }): Promise<TemplateDetail> {
    return this.send<TemplateDetail>(BASE, 'POST', body);
  }

  save(id: number, body: TemplateSave): Promise<TemplateDetail> {
    return this.send<TemplateDetail>(`${BASE}/${id}`, 'PUT', body);
  }

  /** Finished card videos, for the canvas background only. */
  async finishedVideos(): Promise<FinishedVideo[]> {
    const cards = await this.request<{ id: number; batchName: string; cardNumber: number; output: unknown }[]>('/api/production/batches');
    return cards
      .filter((card) => card.output)
      .map((card) => ({ id: card.id, name: `${card.batchName} ${card.cardNumber}`, src: `/api/production/passes/${card.id}/output` }));
  }
}

export const templatesApi = new TemplatesApi();
