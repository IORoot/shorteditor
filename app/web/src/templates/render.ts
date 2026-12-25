import { drawTemplate, type DrawnTemplate } from '../shared/drawing/draw';

let current: (DrawnTemplate & { width: number; height: number }) | null = null;

declare global {
  interface Window {
    setTemplate: (template: DrawnTemplate & { width: number; height: number }) => void;
    showTime: (time: number) => string;
  }
}

window.setTemplate = (template) => {
  current = template;
};

window.showTime = () => {
  const stage = document.getElementById('stage');
  if (!stage || !current) return '';
  return drawTemplate(stage, current, { width: current.width, height: current.height });
};
