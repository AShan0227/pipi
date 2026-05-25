/** @jsxImportSource @revideo/2d */
import {Img, Layout, Rect, Txt, Video, makeScene2D} from '@revideo/2d';
import {all, createRef, easeOutCubic, useScene, waitFor} from '@revideo/core';

function asText(value: unknown, fallback = '') {
  return typeof value === 'string' && value.trim() ? value.trim() : fallback;
}

function sourceKind(path: string) {
  if (/\.(png|jpe?g|webp|bmp|gif|svg)$/i.test(path)) return 'image';
  if (/\.(mp4|mov|webm|m4v)$/i.test(path)) return 'video';
  return '';
}

function firstLabel(spec: any) {
  const callout = Array.isArray(spec?.callouts) ? spec.callouts.find((item: any) => item?.label || item?.text) : null;
  const beat = Array.isArray(spec?.beats) ? spec.beats.find((item: any) => item?.text) : null;
  return asText(callout?.label, asText(callout?.text, asText(beat?.text, '重点来了'))).slice(0, 18);
}

function sourceTitle(spec: any) {
  return asText(spec?.source_asset?.title, asText(spec?.source_asset?.asset_id, 'PIPI')).slice(0, 36);
}

function primaryText(spec: any) {
  const preset = asText(spec?.preset);
  if (preset === 'brand_cover_collision') return firstLabel(spec) || sourceTitle(spec) || '先看这个';
  if (preset === 'brand_compare_board') return firstLabel(spec) || '对比一下';
  if (preset === 'source_stage_highlight') return firstLabel(spec) || '看来源';
  if (preset === 'metric_icon_hit') return firstLabel(spec) || '关键数字';
  if (preset === 'glitch_turn_cut') return firstLabel(spec) || '但问题是';
  if (preset === 'mascot_bubble_commentary') return firstLabel(spec) || '问题来了';
  if (preset === 'takeaway_asset_stack') return firstLabel(spec) || '结论';
  if (preset === 'source_scan' || preset === 'scan_reveal') return firstLabel(spec) || '看来源';
  if (preset === 'number_hit') return firstLabel(spec) || '关键数字';
  if (preset === 'opinion_whip') return firstLabel(spec) || '但问题是';
  if (preset === 'takeaway_pulse' || preset === 'takeaway_hit') return firstLabel(spec) || '结论';
  if (preset === 'cold_open_flash') return firstLabel(spec) || sourceTitle(spec) || '先看这个';
  return firstLabel(spec) || sourceTitle(spec) || 'PIPI';
}

function layerText(layer: any, fallback = '') {
  return asText(layer?.text, asText(layer?.asset_id, asText(layer?.id, fallback))).slice(0, 16);
}

function initialText(value: string) {
  const clean = value.replace(/[^A-Za-z0-9\u4e00-\u9fff]/g, '').trim();
  if (!clean) return 'AI';
  if (/^[A-Za-z]/.test(clean)) return clean.slice(0, 2).toUpperCase();
  return clean.slice(0, 1);
}

function nx(layer: any, width: number) {
  return (Number(layer?.x ?? 0.5) - 0.5) * width;
}

function ny(layer: any, height: number) {
  return (Number(layer?.y ?? 0.5) - 0.5) * height;
}

function IconCard({layer, width, height, index}: any) {
  const text = layerText(layer, `AI${index + 1}`);
  const imagePath = asText(layer?.path);
  const hasImage = sourceKind(imagePath) === 'image';
  const s = Number(layer?.scale ?? 1);
  const card = Math.min(230, width * 0.18) * s;
  return (
    <Layout x={nx(layer, width)} y={ny(layer, height)} width={card} height={card + 44} layout={false} zIndex={Number(layer?.z ?? 1)}>
      <Rect y={-18} width={card} height={card} radius={34} fill={'#FFFFFF'} shadowColor={'#76F4E6'} shadowBlur={22} />
      {hasImage ? (
        <Img y={-18} src={imagePath} width={card * 0.78} height={card * 0.78} radius={26} smoothing={true} />
      ) : (
        <Txt
          y={-24}
          width={card * 0.76}
          text={initialText(text)}
          fill={'#2F5BFF'}
          fontFamily={'Arial, PingFang SC, Microsoft YaHei, sans-serif'}
          fontSize={Math.min(86, card * 0.40)}
          fontWeight={900}
          textAlign={'center'}
        />
      )}
      <Txt
        y={card * 0.52}
        width={card * 1.35}
        text={text}
        fill={'#FFFFFF'}
        fontFamily={'Arial, PingFang SC, Microsoft YaHei, sans-serif'}
        fontSize={Math.min(30, width / 34)}
        fontWeight={900}
        textAlign={'center'}
        shadowColor={'#6EE7D8'}
        shadowBlur={12}
      />
    </Layout>
  );
}

function SpeechBubble({layer, width, height}: any) {
  const text = layerText(layer, '重点');
  const s = Number(layer?.scale ?? 1);
  const bw = Math.min(width * 0.56, 470) * s;
  const bh = Math.min(height * 0.070, 116) * s;
  return (
    <Layout x={nx(layer, width)} y={ny(layer, height)} width={bw} height={bh + 36} layout={false} zIndex={Number(layer?.z ?? 2)}>
      <Rect width={bw} height={bh} radius={20} fill={'#FFFFFF'} stroke={'#D1D5DB'} lineWidth={3} shadowColor={'#000000'} shadowBlur={10} opacity={0.98} />
      <Rect y={bh * 0.42} x={bw * 0.20} width={34} height={34} radius={4} rotation={45} fill={'#FFFFFF'} stroke={'#D1D5DB'} lineWidth={2} />
      <Txt
        width={bw * 0.84}
        text={text}
        fill={'#333333'}
        fontFamily={'Arial, PingFang SC, Microsoft YaHei, sans-serif'}
        fontSize={Math.min(40, width / 25)}
        fontWeight={900}
        textAlign={'center'}
      />
    </Layout>
  );
}

function MetricBadge({layer, width, height}: any) {
  const text = layerText(layer, 'VS');
  const s = Number(layer?.scale ?? 1);
  const bw = Math.min(width * 0.34, 320) * s;
  return (
    <Layout x={nx(layer, width)} y={ny(layer, height)} width={bw} height={92 * s} layout={false} zIndex={Number(layer?.z ?? 3)}>
      <Rect width={bw} height={86 * s} radius={18} fill={'#0A1020'} stroke={'#FFD60A'} lineWidth={4} shadowColor={'#FFD60A'} shadowBlur={18} opacity={0.94} />
      <Txt
        width={bw * 0.86}
        text={text}
        fill={'#FFD60A'}
        fontFamily={'Arial, PingFang SC, Microsoft YaHei, sans-serif'}
        fontSize={Math.min(64, width / 17)}
        fontWeight={900}
        textAlign={'center'}
      />
    </Layout>
  );
}

function HeadlineLayer({layer, width, height}: any) {
  const text = layerText(layer, '重点');
  return (
    <Txt
      x={nx(layer, width)}
      y={ny(layer, height)}
      width={width * 0.82}
      text={text}
      fill={'#FFFFFF'}
      fontFamily={'Arial, PingFang SC, Microsoft YaHei, sans-serif'}
      fontSize={Math.min(84, width / 11)}
      fontWeight={900}
      textAlign={'center'}
      shadowColor={'#6EE7D8'}
      shadowBlur={16}
      zIndex={Number(layer?.z ?? 4)}
    />
  );
}

function FrontierLayers({spec, width, height}: any) {
  const layers = Array.isArray(spec?.asset_layers) ? spec.asset_layers : [];
  return (
    <>
      <Txt
        y={-height * 0.36}
        width={width * 1.4}
        text={sourceTitle(spec)}
        fill={'#5D79FF'}
        fontFamily={'Arial, PingFang SC, Microsoft YaHei, sans-serif'}
        fontSize={Math.min(112, width / 7.8)}
        fontWeight={900}
        textAlign={'center'}
        opacity={0.20}
      />
      <Rect y={height * 0.22} width={width * 0.74} height={8} radius={8} fill={'#FFFFFF'} opacity={0.24} shadowColor={'#6EE7D8'} shadowBlur={30} />
      {layers.map((layer: any, index: number) => {
        const type = asText(layer?.type, 'headline');
        if (type === 'brand_icon') return <IconCard layer={layer} width={width} height={height} index={index} />;
        if (type === 'speech_bubble') return <SpeechBubble layer={layer} width={width} height={height} />;
        if (type === 'metric_bar') return <MetricBadge layer={layer} width={width} height={height} />;
        if (type === 'hud') {
          return <Rect x={nx(layer, width)} y={ny(layer, height)} width={width * 0.78} height={height * 0.46} radius={28} stroke={'#6EE7D8'} lineWidth={3} opacity={0.44} />;
        }
        return <HeadlineLayer layer={layer} width={width} height={height} />;
      })}
    </>
  );
}

function MediaNode({kind, sourcePath, width, height, fitMode, mediaRef}: any) {
  const mediaWidth = fitMode === 'cover' ? width : width * 0.88;
  const mediaHeight = fitMode === 'cover' ? height : height * 0.62;
  if (kind === 'image') {
    return <Img ref={mediaRef} src={sourcePath} width={mediaWidth} height={mediaHeight} radius={22} smoothing={true} />;
  }
  if (kind === 'video') {
    return <Video ref={mediaRef} src={sourcePath} width={mediaWidth} height={mediaHeight} radius={22} loop={true} play={true} volume={0} decoder={'web'} />;
  }
  return <Rect ref={mediaRef} width={mediaWidth} height={mediaHeight} radius={22} fill={'#03070B'} opacity={0.88} />;
}

export default makeScene2D('pipi-motion', function* (view) {
  const variables = useScene().variables;
  const spec = variables.get<any>('spec', {})();
  const width = Number(variables.get<number>('width', 1080)());
  const height = Number(variables.get<number>('height', 1920)());
  const duration = Math.max(0.5, Number(variables.get<number>('duration', spec.duration ?? 3)()));
  const sourcePath = asText(spec?.source_asset?.path);
  const preset = asText(spec?.preset, 'slow_push');
  const component = asText(spec?.component, 'asset_focus');
  const fitMode = asText(spec?.fit_mode, 'cover');
  const kind = sourceKind(sourcePath);
  const title = primaryText(spec);
  const source = sourceTitle(spec);
  const isSourceScan = preset === 'source_scan' || preset === 'scan_reveal' || preset === 'source_stage_highlight' || component === 'source_zoom' || component === 'source_stage';
  const isFrontierScene = ['brand_cover_collision', 'brand_compare_board', 'mascot_bubble_commentary', 'metric_icon_hit', 'glitch_turn_cut', 'takeaway_asset_stack'].includes(preset) || ['brand_asset_scene', 'brand_compare'].includes(component);
  const media = createRef<any>();
  const titleRef = createRef<Txt>();
  const subRef = createRef<Txt>();
  const flash = createRef<Rect>();
  const scan = createRef<Rect>();
  const bar = createRef<Rect>();
  const frame = createRef<Rect>();
  const card = createRef<Layout>();

  view.fill('#03070B');
  view.add(
    <Layout width={width} height={height} layout={false}>
      <Rect width={width} height={height} fill={'#03070B'} />
      <Rect ref={flash} width={width} height={height} fill={'#6EE7D8'} opacity={0} />
      <Layout ref={card} width={width} height={height} layout={false} opacity={preset === 'cold_open_flash' ? 0.18 : 1}>
        <MediaNode kind={kind} sourcePath={sourcePath} width={width} height={height} fitMode={fitMode} mediaRef={media} />
      </Layout>
      <FrontierLayers spec={spec} width={width} height={height} />
      <Rect
        ref={frame}
        width={width * 0.90}
        height={height * 0.62}
        radius={28}
        stroke={'#6EE7D8'}
        lineWidth={3}
        opacity={isSourceScan ? 0.48 : 0}
      />
      <Rect ref={scan} x={0} y={-height * 0.32} width={width} height={4} fill={'#FFD60A'} opacity={0} />
      <Rect ref={bar} y={height * 0.20} width={0} height={9} radius={5} fill={'#6EE7D8'} />
      <Txt
        ref={titleRef}
        y={isSourceScan ? height * 0.33 : 0}
        width={width * 0.84}
        text={title}
        fill={'#FFFFFF'}
        fontFamily={'Arial, PingFang SC, Microsoft YaHei, sans-serif'}
        fontSize={preset === 'number_hit' ? Math.min(126, width / 7.5) : Math.min(86, width / 11.5)}
        fontWeight={900}
        textAlign={'center'}
        lineHeight={preset === 'number_hit' ? 138 : 94}
        opacity={0}
        scale={1.18}
      />
      <Txt
        ref={subRef}
        y={isSourceScan ? -height * 0.40 : height * 0.16}
        width={width * 0.78}
        text={source}
        fill={'#FFD60A'}
        fontFamily={'Arial, PingFang SC, Microsoft YaHei, sans-serif'}
        fontSize={Math.min(34, width / 30)}
        fontWeight={800}
        textAlign={'center'}
        opacity={0}
      />
    </Layout>,
  );

  if (preset === 'brand_cover_collision') {
    yield* all(flash().opacity(0.30, 0.06), card().opacity(0.68, 0.12), titleRef().opacity(1, 0.10), titleRef().scale(1, 0.22, easeOutCubic));
    yield* all(flash().opacity(0, 0.14), bar().width(width * 0.68, 0.22, easeOutCubic), subRef().opacity(source ? 0.92 : 0, 0.18));
    yield* waitFor(Math.max(0.32, duration - 0.62));
    return;
  }

  if (preset === 'brand_compare_board' || preset === 'mascot_bubble_commentary') {
    yield* all(card().opacity(0.78, 0.16), flash().opacity(0.16, 0.05), titleRef().opacity(1, 0.14), titleRef().scale(1, 0.20, easeOutCubic));
    yield* all(flash().opacity(0, 0.12), bar().width(width * 0.52, 0.24, easeOutCubic), subRef().opacity(source ? 0.72 : 0, 0.18));
    yield* waitFor(Math.max(0.35, duration - 0.58));
    return;
  }

  if (preset === 'metric_icon_hit') {
    yield* all(titleRef().opacity(1, 0.08), titleRef().scale(0.94, 0.16, easeOutCubic), flash().opacity(0.22, 0.05));
    yield* all(titleRef().scale(1.03, 0.12, easeOutCubic), flash().opacity(0, 0.12), bar().width(width * 0.50, 0.20, easeOutCubic));
    yield* waitFor(Math.max(0.35, duration - 0.58));
    return;
  }

  if (preset === 'glitch_turn_cut') {
    yield* all(card().scale(1.045, 0.14, easeOutCubic), flash().opacity(0.24, 0.05), titleRef().opacity(1, 0.10), titleRef().scale(1, 0.16, easeOutCubic));
    yield* all(flash().opacity(0, 0.09), bar().width(width * 0.56, 0.18, easeOutCubic));
    yield* waitFor(Math.max(0.32, duration - 0.46));
    return;
  }

  if (preset === 'takeaway_asset_stack') {
    yield* all(titleRef().opacity(1, 0.15), titleRef().scale(1, 0.22, easeOutCubic), bar().width(width * 0.64, 0.28, easeOutCubic));
    yield* waitFor(Math.max(0.34, duration - 0.45));
    return;
  }

  if (preset === 'cold_open_flash') {
    yield* all(flash().opacity(0.28, 0.06), titleRef().opacity(1, 0.08), titleRef().scale(1, 0.18, easeOutCubic));
    yield* all(flash().opacity(0, 0.12), bar().width(width * 0.58, 0.18, easeOutCubic), subRef().opacity(source ? 1 : 0, 0.18));
    yield* waitFor(Math.max(0.28, duration - 0.58));
    return;
  }

  if (preset === 'number_hit') {
    yield* all(titleRef().opacity(1, 0.08), titleRef().scale(0.96, 0.16, easeOutCubic), flash().opacity(0.20, 0.05));
    yield* all(titleRef().scale(1.02, 0.12, easeOutCubic), flash().opacity(0, 0.12), bar().width(width * 0.46, 0.20, easeOutCubic));
    yield* subRef().opacity(source ? 0.88 : 0, 0.18);
    yield* waitFor(Math.max(0.35, duration - 0.62));
    return;
  }

  if (isSourceScan) {
    yield* all(card().opacity(1, 0.18), frame().opacity(0.56, 0.2), subRef().opacity(source ? 1 : 0, 0.18));
    yield* scan().opacity(0.72, 0.08);
    yield* all(scan().y(height * 0.24, Math.max(0.6, duration * 0.48), easeOutCubic), media().scale(1.025, Math.max(0.6, duration * 0.58), easeOutCubic));
    yield* all(scan().opacity(0, 0.12), titleRef().opacity(1, 0.18), titleRef().scale(1, 0.18, easeOutCubic), bar().width(width * 0.36, 0.2, easeOutCubic));
    yield* waitFor(Math.max(0.2, duration * 0.16));
    return;
  }

  if (preset === 'opinion_whip') {
    yield* all(card().scale(1.035, 0.22, easeOutCubic), flash().opacity(0.18, 0.05));
    yield* all(flash().opacity(0, 0.10), titleRef().opacity(1, 0.12), titleRef().scale(1, 0.18, easeOutCubic));
    yield* bar().width(width * 0.52, 0.20, easeOutCubic);
    yield* waitFor(Math.max(0.32, duration - 0.55));
    return;
  }

  if (preset === 'takeaway_pulse' || preset === 'takeaway_hit') {
    yield* all(titleRef().opacity(1, 0.16), titleRef().scale(1, 0.22, easeOutCubic), bar().width(width * 0.58, 0.28, easeOutCubic));
    yield* all(titleRef().scale(1.035, 0.16, easeOutCubic), flash().opacity(0.10, 0.05));
    yield* all(titleRef().scale(1, 0.16, easeOutCubic), flash().opacity(0, 0.10));
    yield* waitFor(Math.max(0.32, duration - 0.75));
    return;
  }

  yield* all(card().opacity(1, 0.22), media().scale(1.025, Math.max(0.5, duration - 0.3), easeOutCubic));
});
