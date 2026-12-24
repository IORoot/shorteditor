import { HttpClient } from '../../shared/lib/http';
import type { Shape, TextLayer } from '../../shared/drawing/draw';

const BASE = '/api/templates';

export interface TemplateSummary {
  id: number;
  name: string;
  shape: Shape;
}

export interface TemplateDetail extends TemplateSummary {
  layers: TextLayer[];
}

export interface TemplateSave {
  name: string;
  shape: Shape;
  layers: TextLayer[];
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
}

export const templatesApi = new TemplatesApi();
