"use client";

import { useEffect, useRef } from "react";

interface Particle {
  x: number;
  y: number;
  z: number;
  targetX: number;
  targetY: number;
  targetZ: number;
  vx: number;
  vy: number;
  vz: number;
  size: number;
  alpha: number;
  angle: number;
  orbitRadius: number;
  orbitSpeed: number;
  isTextPoint: boolean;
  isBorderPoint: boolean;
  spawnThreshold: number;
}

interface OrbitingHaloParticle {
  angle: number;
  speed: number;
  radiusX: number;
  radiusY: number;
  hubX: number;
  hubY: number;
  inclineAngle: number;
  zAmplitude: number;
  size: number;
  alpha: number;
  twinkleSpeed: number;
  twinkleOffset: number;
}

interface StaticStar {
  x: number;
  y: number;
  size: number;
  baseAlpha: number;
  twinkleSpeed: number;
  twinkleOffset: number;
}

export default function VectorPointGalaxyCanvas({
  interactive = true,
  className = "",
}: {
  interactive?: boolean;
  className?: string;
}) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const mouseRef = useRef({
    x: -1000,
    y: -1000,
    isHovered: false,
    radius: 140,
    tiltX: 0,
    tiltY: 0,
  });

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let animationFrameId = 0;
    let dpr = Math.min(window.devicePixelRatio || 1, 2);
    let width = canvas.parentElement?.clientWidth || window.innerWidth || 0;
    let height = canvas.parentElement?.clientHeight || 750;

    const getBrandLayout = (w: number, h: number) => {
      const safeW = Math.max(1, w);
      const safeH = Math.max(1, h);
      const isCompact = safeW < 640;
      const fontSize = isCompact
        ? Math.max(26, Math.min(safeW * 0.105, safeH * 0.24, 58))
        : Math.max(48, Math.min(safeW * 0.088, safeH * 0.34, 134));
      const textY = safeH * (isCompact ? 0.42 : 0.49);
      const maxTextWidth = safeW * 0.88;
      return { isCompact, fontSize, textY, maxTextWidth };
    };

    const syncCanvasSize = () => {
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      width = Math.max(0, Math.floor(canvas.parentElement?.clientWidth || 0));
      height = Math.max(0, Math.floor(canvas.parentElement?.clientHeight || 0));
      if (width <= 0 || height <= 0) {
        return false;
      }
      canvas.width = Math.max(1, Math.floor(width * dpr));
      canvas.height = Math.max(1, Math.floor(height * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      return true;
    };
    syncCanvasSize();

    const handleResize = () => {
      if (!canvas || !canvas.parentElement) return;
      if (syncCanvasSize()) {
        initSystem();
      }
    };

    window.addEventListener("resize", handleResize);

    // High-Precision Structural Border & Stardust Sampling (No Scanlines, Crisp Edges)
    const generateGrandBrandPoints = (w: number, h: number) => {
      const safeW = Math.floor(w);
      const safeH = Math.floor(h);
      if (safeW < 4 || safeH < 4) {
        return { borderPoints: [], interiorPoints: [] };
      }

      const offscreen = document.createElement("canvas");
      offscreen.width = safeW;
      offscreen.height = safeH;
      const offCtx = offscreen.getContext("2d");
      if (!offCtx) return { borderPoints: [], interiorPoints: [] };

      offCtx.fillStyle = "#000000";
      offCtx.fillRect(0, 0, safeW, safeH);

      const { fontSize, textY, maxTextWidth } = getBrandLayout(safeW, safeH);
      offCtx.font = `900 ${fontSize}px "Space Grotesk", "Arial Black", "Inter", sans-serif`;
      offCtx.textAlign = "center";
      offCtx.textBaseline = "middle";
      offCtx.fillStyle = "#ffffff";
      offCtx.fillText("RESEARCHLENS", safeW / 2, textY, maxTextWidth);

      const imgData = offCtx.getImageData(0, 0, safeW, safeH);
      const data = imgData.data;

      const borderPoints: { x: number; y: number }[] = [];
      const interiorPoints: { x: number; y: number }[] = [];

      const isOpaque = (px: number, py: number) => {
        if (px < 0 || px >= safeW || py < 0 || py >= safeH) return false;
        return data[(py * safeW + px) * 4] > 100;
      };

      // High-Density Sampling (slightly lighter step on compact mobile screens for smooth 60fps)
      const step = safeW < 640 ? 3 : 3;

      for (let y = step; y < safeH - step; y += step) {
        for (let x = step; x < safeW - step; x += step) {
          if (isOpaque(x, y)) {
            // Check boundary perimeter using 8-connectivity for complete crisp border detection
            const isBorder = 
              !isOpaque(x - step, y) || 
              !isOpaque(x + step, y) || 
              !isOpaque(x, y - step) || 
              !isOpaque(x, y + step) ||
              !isOpaque(x - step, y - step) ||
              !isOpaque(x + step, y + step) ||
              !isOpaque(x - step, y + step) ||
              !isOpaque(x + step, y - step);

            if (isBorder) {
              // Border points lock onto exact glyph boundary without jitter
              borderPoints.push({
                x: x - safeW / 2,
                y: y - safeH / 2,
              });
            } else {
              // Anti-scanline micro-jitter for organic cosmic stardust texture
              const jx = (Math.random() - 0.5) * 1.4;
              const jy = (Math.random() - 0.5) * 1.4;
              interiorPoints.push({
                x: x + jx - safeW / 2,
                y: y + jy - safeH / 2,
              });
            }
          }
        }
      }

      return { borderPoints, interiorPoints };
    };

    const particles: Particle[] = [];
    const orbitingHaloParticles: OrbitingHaloParticle[] = [];
    const staticStars: StaticStar[] = [];

    const initSystem = () => {
      particles.length = 0;
      orbitingHaloParticles.length = 0;
      staticStars.length = 0;

      if (width < 4 || height < 4) {
        return;
      }

      // 0. Cosmic Static Background Stars ("background me bhi to static rakh")
      const STATIC_STAR_COUNT = 90;
      for (let i = 0; i < STATIC_STAR_COUNT; i++) {
        staticStars.push({
          x: Math.random() * width,
          y: Math.random() * height,
          size: Math.random() * 0.7 + 0.6,
          baseAlpha: Math.random() * 0.4 + 0.25,
          twinkleSpeed: Math.random() * 1.5 + 0.8,
          twinkleOffset: Math.random() * Math.PI * 2,
        });
      }

      const { fontSize } = getBrandLayout(width, height);
      const { borderPoints, interiorPoints } = generateGrandBrandPoints(width, height);
      const allTextPoints = [...borderPoints, ...interiorPoints];
      const targetCount = allTextPoints.length;
      const borderCount = borderPoints.length;
      
      const TOTAL_POINTS = targetCount;

      // 1. Text Particles that form RESEARCHLENS
      for (let i = 0; i < TOTAL_POINTS; i++) {
        const initialAngle = Math.random() * Math.PI * 2;
        const initialRadius = Math.random() * (width * 0.65) + 80;
        const initialZ = (Math.random() - 0.5) * 400;

        const isBorder = i < borderCount;
        const targetP = allTextPoints[i];

        // Progressive spawn: starts with initial seed points, streams in remaining points smoothly
        const spawnThreshold = i < 40 
          ? 0 
          : Math.pow((i - 40) / Math.max(1, TOTAL_POINTS - 40), 1.15) * 0.82;

        particles.push({
          x: Math.cos(initialAngle) * initialRadius,
          y: Math.sin(initialAngle) * (initialRadius * 0.5),
          z: initialZ,
          targetX: targetP.x,
          targetY: targetP.y,
          targetZ: 0, // Zero Z-offset ensures 100% pixel-perfect alignment with metallic stroke
          vx: (Math.random() - 0.5) * 0.2,
          vy: (Math.random() - 0.5) * 0.2,
          vz: (Math.random() - 0.5) * 0.1,
          size: isBorder ? (Math.random() * 0.4 + 1.2) : (Math.random() * 0.35 + 0.85),
          alpha: isBorder ? 1.0 : (Math.random() * 0.25 + 0.75),
          angle: initialAngle,
          orbitRadius: initialRadius,
          orbitSpeed: (Math.random() * 0.016 + 0.006) * (Math.random() > 0.5 ? 1 : -1),
          isTextPoint: true,
          isBorderPoint: isBorder,
          spawnThreshold,
        });
      }

      // 2. Extra Orbiting Halo Particles orbiting RESEARCHLENS
      const HALO_COUNT = 140;
      const wordHalfSpan = Math.min(width * 0.42, fontSize * 4.2);

      for (let i = 0; i < HALO_COUNT; i++) {
        const hubSelector = i % 4;
        let hubX = 0;
        let radiusX = 0;
        let radiusY = 0;
        let zAmplitude = 110;

        if (hubSelector === 0) {
          hubX = -wordHalfSpan * 0.55;
          radiusX = fontSize * (0.9 + Math.random() * 0.6);
          radiusY = fontSize * (0.65 + Math.random() * 0.45);
          zAmplitude = 110;
        } else if (hubSelector === 1) {
          hubX = 0;
          radiusX = fontSize * (1.1 + Math.random() * 0.7);
          radiusY = fontSize * (0.65 + Math.random() * 0.45);
          zAmplitude = 100;
        } else if (hubSelector === 2) {
          hubX = wordHalfSpan * 0.55;
          radiusX = fontSize * (0.9 + Math.random() * 0.6);
          radiusY = fontSize * (0.65 + Math.random() * 0.45);
          zAmplitude = 110;
        } else {
          hubX = 0;
          radiusX = wordHalfSpan * 1.15 + (Math.random() - 0.5) * 40;
          radiusY = fontSize * 1.05 + (Math.random() - 0.5) * 30;
          zAmplitude = 140;
        }

        orbitingHaloParticles.push({
          angle: Math.random() * Math.PI * 2,
          speed: (Math.random() * 0.012 + 0.005) * (Math.random() > 0.4 ? 1 : -1),
          radiusX,
          radiusY,
          hubX,
          hubY: 0,
          inclineAngle: (Math.random() - 0.5) * 0.7, // 3D orbital tilt
          zAmplitude,
          size: Math.random() * 0.8 + 1.4, // Solid, clean stardust dots
          alpha: 1.0, // Solid type opacity
          twinkleSpeed: Math.random() * 2 + 1,
          twinkleOffset: Math.random() * Math.PI * 2,
        });
      }
    };

    initSystem();

    let convergenceProgress = 0;
    let assemblyGlow = 0; // Activates smoothly once RAG is formed
    let globalTimer = 0;
    const fov = 460;

    const render = () => {
      if (width <= 0 || height <= 0) {
        if (isVisible) {
          animationFrameId = requestAnimationFrame(render);
        }
        return;
      }
      ctx.clearRect(0, 0, width, height);

      // Progressive point inflow
      if (convergenceProgress < 1) {
        convergenceProgress += 0.009;
      }
      
      // Post-assembly radiant glow ramps up
      if (convergenceProgress >= 0.85 && assemblyGlow < 1) {
        assemblyGlow = Math.min(1, assemblyGlow + 0.025);
      }

      globalTimer += 0.02;

      // 0. RENDER BACKGROUND COSMIC STATIC STARS
      for (let i = 0; i < staticStars.length; i++) {
        const star = staticStars[i];
        const twinkle = Math.sin(globalTimer * star.twinkleSpeed + star.twinkleOffset) * 0.25 + 0.75;
        ctx.beginPath();
        ctx.arc(star.x, star.y, star.size, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(255, 255, 255, ${star.baseAlpha * twinkle})`;
        ctx.fill();
      }

      const projScale = fov / 420;
      const { fontSize, textY, maxTextWidth } = getBrandLayout(width, height);
      const localTextY = textY - height / 2;
      const curTextY = height / 2 + localTextY * projScale;
      const currentFontSize = fontSize * projScale;
      const currentMaxWidth = maxTextWidth * projScale;
      const brandHalfSpan = Math.min(currentMaxWidth * 0.5, currentFontSize * 3.9);
      const baseline = curTextY + currentFontSize * 0.34;

      // 0.4. GLASS CONTACT SHADOW & COMPACT VERTICAL REFLECTION DIRECTLY UNDERNEATH RESEARCHLENS
      if (assemblyGlow > 0.05) {
        ctx.save();

        const shadowGrad = ctx.createRadialGradient(width / 2, baseline + 1, 8, width / 2, baseline + 1, brandHalfSpan);
        shadowGrad.addColorStop(0, `rgba(0, 0, 0, ${0.9 * assemblyGlow})`);
        shadowGrad.addColorStop(0.55, `rgba(0, 0, 0, ${0.5 * assemblyGlow})`);
        shadowGrad.addColorStop(1, "transparent");

        ctx.fillStyle = shadowGrad;
        ctx.beginPath();
        ctx.ellipse(width / 2, baseline + 1, brandHalfSpan, Math.max(4, currentFontSize * 0.06), 0, 0, Math.PI * 2);
        ctx.fill();

        const reflHeight = currentFontSize * 0.34;
        ctx.beginPath();
        ctx.rect(0, baseline - 1, width, reflHeight);
        ctx.clip();

        ctx.translate(0, baseline);
        ctx.scale(1, -0.42);
        ctx.translate(0, -baseline);

        const reflGrad = ctx.createLinearGradient(0, baseline, 0, curTextY - currentFontSize * 0.35);
        reflGrad.addColorStop(0, `rgba(255, 255, 255, ${0.28 * assemblyGlow})`);
        reflGrad.addColorStop(0.4, `rgba(203, 213, 225, ${0.1 * assemblyGlow})`);
        reflGrad.addColorStop(1, "transparent");

        ctx.font = `900 ${currentFontSize}px "Space Grotesk", "Arial Black", "Inter", sans-serif`;
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillStyle = reflGrad;
        ctx.fillText("RESEARCHLENS", width / 2, curTextY, currentMaxWidth);

        ctx.strokeStyle = `rgba(226, 232, 240, ${0.12 * assemblyGlow})`;
        ctx.lineWidth = 1;
        ctx.strokeText("RESEARCHLENS", width / 2, curTextY, currentMaxWidth);

        ctx.restore();
      }

      // 1. RENDER MAIN R A G TEXT PARTICLES
      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];

        if (convergenceProgress < p.spawnThreshold) {
          continue;
        }

        const particleSpawnRange = 1 - p.spawnThreshold;
        const particleProgress = particleSpawnRange > 0 
          ? Math.min(1, (convergenceProgress - p.spawnThreshold) / particleSpawnRange)
          : 1;

        p.angle += p.orbitSpeed;
        const orbitX = Math.cos(p.angle) * p.orbitRadius;
        const orbitY = Math.sin(p.angle) * (p.orbitRadius * 0.5);

        if (p.isTextPoint) {
          const targetCurrentX = orbitX * (1 - particleProgress) + p.targetX * particleProgress;
          const targetCurrentY = orbitY * (1 - particleProgress) + p.targetY * particleProgress;
          const targetCurrentZ = p.targetZ * particleProgress;

          p.x += (targetCurrentX - p.x) * 0.13;
          p.y += (targetCurrentY - p.y) * 0.13;
          p.z += (targetCurrentZ - p.z) * 0.13;

          if (particleProgress > 0.85 && !p.isBorderPoint) {
            p.x += Math.sin(globalTimer + i * 0.3) * 0.08;
            p.y += Math.cos(globalTimer + i * 0.3) * 0.08;
          }
        } else {
          p.x += p.vx;
          p.y += p.vy;
          p.z += p.vz;
          if (Math.abs(p.x) > width * 0.48) p.vx *= -1;
          if (Math.abs(p.y) > height * 0.48) p.vy *= -1;
        }

        const screenZ = p.z + 420;
        if (screenZ <= 10) continue;

        const scale = fov / screenZ;
        const screenX = width / 2 + p.x * scale;
        const screenY = height / 2 + p.y * scale;

        if (!Number.isFinite(screenX) || !Number.isFinite(screenY)) continue;

        const currentSize = p.size * scale;
        const currentAlpha = Math.min(1, Math.max(0.2, p.alpha * scale));

        ctx.beginPath();
        ctx.arc(screenX, screenY, Math.max(0.7, currentSize), 0, Math.PI * 2);

        // Radiant bloom: crisp illumination on border points
        if (p.isBorderPoint && assemblyGlow > 0.1) {
          ctx.shadowColor = "#ffffff";
          ctx.shadowBlur = 4;
          ctx.fillStyle = "#ffffff";
        } else {
          ctx.shadowBlur = 0;
          ctx.fillStyle = `rgba(255, 255, 255, ${currentAlpha})`;
        }

        ctx.fill();
      }

      ctx.shadowBlur = 0;

      // 1.5. SCULPTED METALLIC SILVER FRAME & SPECULAR SHINING SWEEP FOR RESEARCHLENS
      if (assemblyGlow > 0.05) {
        ctx.save();
        ctx.translate(width / 2, height / 2);
        ctx.scale(projScale, projScale);

        const localWordSpan = Math.min(maxTextWidth * 0.5, fontSize * 3.8);

        ctx.font = `900 ${fontSize}px "Space Grotesk", "Arial Black", "Inter", sans-serif`;
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";

        const silverFrameGrad = ctx.createLinearGradient(
          -localWordSpan, localTextY - fontSize * 0.45,
          localWordSpan, localTextY + fontSize * 0.45
        );
        silverFrameGrad.addColorStop(0.0, `rgba(203, 213, 225, ${0.85 * assemblyGlow})`);
        silverFrameGrad.addColorStop(0.25, `rgba(255, 255, 255, ${0.98 * assemblyGlow})`);
        silverFrameGrad.addColorStop(0.5, `rgba(148, 163, 184, ${0.72 * assemblyGlow})`);
        silverFrameGrad.addColorStop(0.75, `rgba(248, 250, 252, ${0.98 * assemblyGlow})`);
        silverFrameGrad.addColorStop(1.0, `rgba(203, 213, 225, ${0.85 * assemblyGlow})`);

        ctx.strokeStyle = silverFrameGrad;
        ctx.lineWidth = 1.8 / projScale;
        ctx.shadowColor = "#ffffff";
        ctx.shadowBlur = 4 * assemblyGlow;
        ctx.strokeText("RESEARCHLENS", 0, localTextY, maxTextWidth);
        ctx.shadowBlur = 0;

        // Specular shine sweep across RESEARCHLENS
        const shineInterval = 4.2;
        const shineTime = (globalTimer * 0.65) % shineInterval;
        if (shineTime < 1.6 && assemblyGlow > 0.2) {
          const progress = shineTime / 1.6;
          const leftX = -localWordSpan;
          const rightX = localWordSpan;
          const currentShineX = leftX + progress * (rightX - leftX);
          const bandWidth = fontSize * 0.85;

          const sweepGrad = ctx.createLinearGradient(
            currentShineX - bandWidth, localTextY - fontSize * 0.4,
            currentShineX + bandWidth, localTextY + fontSize * 0.4
          );
          sweepGrad.addColorStop(0, "transparent");
          sweepGrad.addColorStop(0.35, "rgba(255, 255, 255, 0.1)");
          sweepGrad.addColorStop(0.5, `rgba(255, 255, 255, ${0.95 * assemblyGlow})`);
          sweepGrad.addColorStop(0.65, "rgba(255, 255, 255, 0.1)");
          sweepGrad.addColorStop(1, "transparent");

          ctx.strokeStyle = sweepGrad;
          ctx.lineWidth = 2.8 / projScale;
          ctx.shadowColor = "#ffffff";
          ctx.shadowBlur = 10;
          ctx.strokeText("RESEARCHLENS", 0, localTextY, maxTextWidth);
          ctx.shadowBlur = 0;
        }

        // Sparkling Diamond Star Glints
        if (assemblyGlow > 0.25) {
          const drawStarGlint = (gx: number, gy: number, glintPhase: number) => {
            const glintAlpha = Math.max(0, Math.sin(glintPhase) * assemblyGlow);
            if (glintAlpha <= 0.08) return;

            const armLength = fontSize * 0.11 * (0.8 + Math.sin(glintPhase) * 0.35);
            ctx.save();
            ctx.strokeStyle = `rgba(255, 255, 255, ${glintAlpha * 0.95})`;
            ctx.lineWidth = 1.1 / projScale;
            ctx.beginPath();
            ctx.moveTo(gx - armLength, gy);
            ctx.lineTo(gx + armLength, gy);
            ctx.moveTo(gx, gy - armLength);
            ctx.lineTo(gx, gy + armLength);
            ctx.stroke();

            ctx.fillStyle = `rgba(255, 255, 255, ${glintAlpha})`;
            ctx.beginPath();
            ctx.arc(gx, gy, 1.6 / projScale, 0, Math.PI * 2);
            ctx.fill();
            ctx.restore();
          };

          drawStarGlint(-localWordSpan * 0.85, localTextY - fontSize * 0.36, globalTimer * 2.4);
          drawStarGlint(0, localTextY - fontSize * 0.38, globalTimer * 2.4 + 2.09);
          drawStarGlint(localWordSpan * 0.85, localTextY - fontSize * 0.34, globalTimer * 2.4 + 4.18);
        }

        ctx.restore();
      }

      // 2. RENDER CONTINUOUSLY ORBITING HALO PARTICLES AROUND RAG ("eske banne ke baad points jo around ghoomte rahe")
      if (convergenceProgress > 0.6) {
        const haloFade = Math.min(1, (convergenceProgress - 0.6) / 0.3);

        for (let i = 0; i < orbitingHaloParticles.length; i++) {
          const hp = orbitingHaloParticles[i];

          // Continuous orbital revolution
          hp.angle += hp.speed;

          // 3D Elliptical position anchored to letter hub
          const ox = Math.cos(hp.angle) * hp.radiusX + hp.hubX;
          const oy = Math.sin(hp.angle) * hp.radiusY;

          // 3D Inclined rotation
          const cosInc = Math.cos(hp.inclineAngle);
          const sinInc = Math.sin(hp.inclineAngle);

          const rotX = ox * cosInc - oy * sinInc;
          const rotY = ox * sinInc + oy * cosInc;
          const rotZ = Math.sin(hp.angle) * hp.zAmplitude;

          // Project to 2D
          const screenZ = rotZ + 420;
          if (screenZ <= 15) continue;

          const scale = fov / screenZ;
          const screenX = width / 2 + rotX * scale;
          const screenY = height / 2 + rotY * scale;

          if (!Number.isFinite(screenX) || !Number.isFinite(screenY)) continue;

          // Solid, crisp, and bright stardust rendering ("solid type me samajh")
          const isFront = rotZ > 0;
          const currentSize = hp.size * scale * (isFront ? 1.25 : 0.95);

          ctx.beginPath();
          ctx.arc(screenX, screenY, Math.max(1.1, currentSize), 0, Math.PI * 2);

          // Solid bright white with radiant bloom
          ctx.shadowColor = "#ffffff";
          ctx.shadowBlur = isFront ? Math.max(5, 8 * assemblyGlow) : 2;
          ctx.fillStyle = isFront ? "#ffffff" : "rgba(255, 255, 255, 0.85)";

          ctx.fill();
        }

        ctx.shadowBlur = 0;
      }

      if (isVisible) {
        animationFrameId = requestAnimationFrame(render);
      }
    };

    let isVisible = true;
    const observer = new IntersectionObserver(
      ([entry]) => {
        const wasVisible = isVisible;
        isVisible = entry.isIntersecting;
        if (!wasVisible && isVisible) {
          animationFrameId = requestAnimationFrame(render);
        }
      },
      { threshold: 0.05 }
    );

    if (canvas) observer.observe(canvas);
    const resizeObserver =
      typeof ResizeObserver !== "undefined" && canvas.parentElement
        ? new ResizeObserver(() => {
            const prevW = width;
            const prevH = height;
            if (syncCanvasSize() && (prevW <= 0 || prevH <= 0 || Math.abs(prevW - width) > 2)) {
              initSystem();
            }
          })
        : null;
    if (resizeObserver && canvas.parentElement) {
      resizeObserver.observe(canvas.parentElement);
    }

    render();

    return () => {
      observer.disconnect();
      resizeObserver?.disconnect();
      window.removeEventListener("resize", handleResize);
      cancelAnimationFrame(animationFrameId);
    };
  }, []);

  return (
    <div className={`relative w-full h-full overflow-hidden ${className}`}>
      <canvas ref={canvasRef} className="absolute inset-0 block w-full h-full pointer-events-none" />
    </div>
  );
}
