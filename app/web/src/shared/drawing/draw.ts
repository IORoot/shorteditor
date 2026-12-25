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
  rotate?: number;
}

export interface DrawnTemplate {
  shape: Shape;
  layers: TextLayer[];
}

export interface DrawOptions {
  /** When false, layers may sit outside the frame. The render keeps the default clip. */
  clip?: boolean;
  /** Editor hit targets: each layer is a named button. */
  labels?: boolean;
}

export function scaleOf(shape: Shape, width: number, height: number): number {
  const design = SHAPE_SIZE[shape];
  return Math.min(width / design.width, height / design.height);
}

export function rotateOf(layer: TextLayer): number {
  return layer.rotate ?? 0;
}

/** Paints one text layer with the same HTML and CSS the render uses. */
export function paintLayer(node: HTMLElement, layer: TextLayer, scale: number): void {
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
  node.style.transform = `rotate(${rotateOf(layer)}deg)`;
  node.style.transformOrigin = 'center center';
}

/** Draws every layer as HTML and CSS. The editor, the tiles and the render page all call this. */
export function drawTemplate(root: HTMLElement, template: DrawnTemplate, size: { width: number; height: number }, options: DrawOptions = {}): string {
  const scale = scaleOf(template.shape, size.width, size.height);
  root.replaceChildren();
  root.style.position = 'relative';
  root.style.width = `${size.width}px`;
  root.style.height = `${size.height}px`;
  root.style.overflow = options.clip === false ? 'visible' : 'hidden';
  root.style.background = 'transparent';
  template.layers.forEach((layer, index) => {
    const node = document.createElement('div');
    paintLayer(node, layer, scale);
    node.dataset.layerIndex = String(index);
    if (options.labels) {
      node.setAttribute('role', 'button');
      node.setAttribute('aria-label', `Layer ${layer.text}`);
      node.tabIndex = 0;
    }
    root.append(node);
  });
  return JSON.stringify(template.layers.map((layer) => [layer.text, layer.x, layer.y, layer.color]));
}
