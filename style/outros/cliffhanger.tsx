/**
 * Pipi 结尾 - "下条说..." 钩子结构
 */
import {AbsoluteFill, interpolate, useCurrentFrame} from 'remotion';

export const Cliffhanger: React.FC<{nextTeaser?: string}> = ({nextTeaser = '下条讲...'}) => {
  const frame = useCurrentFrame();
  const slide = interpolate(frame, [0, 20], [200, 0]);
  return (
    <AbsoluteFill style={{
      backgroundColor: '#FF3B30',
      justifyContent: 'center',
      alignItems: 'center',
      flexDirection: 'column',
    }}>
      <div style={{
        fontSize: 100,
        color: '#FFFFFF',
        fontWeight: 900,
        transform: `translateY(${slide}px)`,
      }}>
        关注 Pipi
      </div>
      <div style={{
        fontSize: 60,
        color: '#FFD60A',
        marginTop: 40,
      }}>
        {nextTeaser}
      </div>
    </AbsoluteFill>
  );
};
