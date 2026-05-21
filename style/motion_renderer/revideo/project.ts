import {makeProject} from '@revideo/core';
import scene from './scene?scene';

export default makeProject({
  scenes: [scene],
  settings: {
    shared: {
      background: '#000000',
      size: {x: 1080, y: 1920},
      range: [0, 3],
    },
    rendering: {
      fps: 30,
      resolutionScale: 1,
      colorSpace: 'srgb',
      exporter: {name: '@revideo/core/wasm'},
    },
    preview: {
      fps: 30,
      resolutionScale: 1,
    },
  },
});
