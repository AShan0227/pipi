/**
 * Pipi 开场片头 - Remotion 模板（Phase 2 接入）
 *
 * 当前 Phase 1 用 PIL/ffmpeg 直接生成简易开场。
 * 后续接 Remotion 项目时，把这个 component 嵌入。
 */
import {AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig} from 'remotion';

export const QuickPunchIntro: React.FC<{title?: string}> = ({title = 'Pipi'}) => {
  const frame = useCurrentFrame();
  const {fps, width, height} = useVideoConfig();

  const scale = interpolate(frame, [0, 10, 20, 30], [0.6, 1.2, 0.95, 1.0]);
  const opacity = interpolate(frame, [0, 6], [0, 1]);

  return (
    <AbsoluteFill style={{
      backgroundColor: '#0A0A0A',
      justifyContent: 'center',
      alignItems: 'center',
    }}>
      <div style={{
        fontSize: 220,
        fontWeight: 900,
        color: '#FFD60A',
        textShadow: '0 0 20px #FF3B30',
        transform: `scale(${scale})`,
        opacity,
      }}>
        {title}
      </div>
      <div style={{
        marginTop: 40,
        fontSize: 48,
        color: '#FFFFFF',
        opacity,
      }}>
        AI 圈最懂八卦的技术宅
      </div>
    </AbsoluteFill>
  );
};
