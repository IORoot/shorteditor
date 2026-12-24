export type Shape = '9:16' | '4:5' | '1:1' | '16:9';

export const SHAPE_SIZE: Record<Shape, { width: number; height: number }> = {
  '9:16': { width: 1080, height: 1920 },
  '4:5': { width: 1080, height: 1350 },
  '1:1': { width: 1080, height: 1080 },
  '16:9': { width: 1920, height: 1080 },
};

export interface TextLayer {
  kind: 'text';
  text: string;
  x: number;
  y: number;
  width: number;
  height: number;
  color: string;
  fontSize: number;
}

export interface DrawnTemplate {
  shape: Shape;
  layers: TextLayer[];
}

export function scaleOf(shape: Shape, width: number, height: number): number {
  const design = SHAPE_SIZE[shape];
  return Math.min(width / design.width, height / design.height);
}

/** Draws every layer as HTML and CSS. The editor, the tiles and the render page all call this. */
export function drawTemplate(root: HTMLElement, template: DrawnTemplate, size: { width: number; height: number }): string {
  const scale = scaleOf(template.shape, size.width, size.height);
  root.replaceChildren();
  root.style.position = 'relative';
  root.style.width = `${size.width}px`;
  root.style.height = `${size.height}px`;
  root.style.overflow = 'hidden';
  root.style.background = 'transparent';
  for (const layer of template.layers) {
    const node = document.createElement('div');
    node.dataset.layer = layer.kind;
    node.textContent = layer.text;
    node.style.position = 'absolute';
    node.style.left = `${layer.x * scale}px`;
    node.style.top = `${layer.y * scale}px`;
    node.style.width = `${layer.width * scale}px`;
    node.style.height = `${layer.height * scale}px`;
    node.style.color = layer.color;
    node.style.font = `700 ${layer.fontSize * scale}px sans-serif`;
    node.style.lineHeight = '1';
    node.style.whiteSpace = 'pre-wrap';
    node.style.overflow = 'hidden';
    root.append(node);
  }
  return JSON.stringify(template.layers.map((layer) => [layer.text, layer.x, layer.y, layer.color]));
}
