/* ============================================================================
 * DAI Omni-Gateway — "Aether Lattice" background
 * A WebGL fullscreen shader: drifting alchemical aether currents + a pulsing
 * data-node lattice + rare amber transmutation sparks, energized by the mouse.
 * Self-contained: injects its own <canvas> behind content (z-index:-1), needs
 * no markup. Degrades silently if WebGL is unavailable (the void bg + .dither
 * grain remain). Respects prefers-reduced-motion (renders one static frame).
 * ========================================================================== */
(function () {
  "use strict";

  function init() {
    if (document.getElementById("aether")) return;

    var canvas = document.createElement("canvas");
    canvas.id = "aether";
    canvas.style.cssText =
      "position:fixed;inset:0;width:100%;height:100%;z-index:-1;pointer-events:none";
    document.body.insertBefore(canvas, document.body.firstChild);

    // alpha:false skips per-frame compositor blending; AA is pointless for a
    // soft fullscreen field; low-power keeps a permanent bg off the dGPU.
    var glOpts = { alpha: false, antialias: false, powerPreference: "low-power" };
    var gl = canvas.getContext("webgl", glOpts) || canvas.getContext("experimental-webgl", glOpts);
    if (!gl) { canvas.remove(); return; }

    var vs =
      "attribute vec2 a_position;" +
      "void main(){gl_Position=vec4(a_position,0.0,1.0);}";

    var fs = [
      "precision mediump float;",
      "uniform vec2 u_resolution;",
      "uniform vec2 u_mouse;",
      "uniform float u_time;",

      "float hash(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453);}",
      "float noise(vec2 p){",
      "  vec2 i=floor(p),f=fract(p);",
      "  float a=hash(i),b=hash(i+vec2(1.0,0.0)),c=hash(i+vec2(0.0,1.0)),d=hash(i+vec2(1.0,1.0));",
      "  vec2 u=f*f*(3.0-2.0*f);",
      "  return mix(mix(a,b,u.x),mix(c,d,u.x),u.y);",
      "}",
      // 4 octaves: visually identical at 10% haze opacity, ~20% cheaper than 5
      "float fbm(vec2 p){float v=0.0,a=0.5;for(int i=0;i<4;i++){v+=a*noise(p);p*=2.02;a*=0.5;}return v;}",

      "void main(){",
      "  vec2 st=gl_FragCoord.xy/u_resolution.xy;",
      "  float aspect=u_resolution.x/u_resolution.y;",
      "  vec2 p=st; p.x*=aspect;",
      "  vec2 m=u_mouse; m.x*=aspect;",
      "  float dist=distance(p,m);",
      "  float interact=smoothstep(0.45,0.0,dist);",

      // aether currents: domain-warped fbm, slow upward drift
      "  vec2 q=p*2.2; q.y-=u_time*0.05;",
      "  float warp=fbm(q+fbm(q*1.5+u_time*0.04));",
      "  float aether=smoothstep(0.45,0.95,warp);",

      // alchemical node lattice (data points)
      "  float scale=26.0;",
      "  vec2 g=p*scale; vec2 cell=floor(g); vec2 fp=fract(g)-0.5;",
      "  float nd=hash(cell);",
      "  float pulse=0.5+0.5*sin(u_time*1.5+nd*6.2831);",
      "  float node=smoothstep(0.13,0.0,length(fp))*step(0.62,nd)*(0.25+0.75*pulse);",

      // rare rising transmutation sparks
      "  float spark=step(0.988,hash(cell+floor(u_time*2.0)))*step(0.5,nd);",

      // DAI brand palette
      "  vec3 voidC=vec3(0.039,0.039,0.047);",
      "  vec3 lapis=vec3(0.624,0.314,0.902);",
      "  vec3 ember=vec3(1.0,0.416,0.102);",
      "  vec3 amber=vec3(0.898,0.722,0.231);",

      "  vec3 col=voidC;",
      "  col+=lapis*aether*0.10;",
      "  col=mix(col,lapis,node*0.5);",
      "  col+=amber*spark*0.6;",

      // mouse energize: shift nearby toward ember + glow
      "  vec3 active=mix(ember,lapis,smoothstep(0.0,0.3,dist));",
      "  col=mix(col,active,interact*interact*(node+aether*0.5));",
      "  col+=ember*(0.012/(dist+0.04))*interact*0.4;",

      "  gl_FragColor=vec4(col,1.0);",
      "}"
    ].join("\n");

    function compile(type, src) {
      var s = gl.createShader(type);
      gl.shaderSource(s, src);
      gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) {
        console.error("[DAI aether]", gl.getShaderInfoLog(s));
        return null;
      }
      return s;
    }

    var v = compile(gl.VERTEX_SHADER, vs);
    var f = compile(gl.FRAGMENT_SHADER, fs);
    if (!v || !f) { canvas.remove(); return; }

    var prog = gl.createProgram();
    gl.attachShader(prog, v);
    gl.attachShader(prog, f);
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) { canvas.remove(); return; }

    var buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER,
      new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]), gl.STATIC_DRAW);

    var aPos = gl.getAttribLocation(prog, "a_position");
    var uRes = gl.getUniformLocation(prog, "u_resolution");
    var uMouse = gl.getUniformLocation(prog, "u_mouse");
    var uTime = gl.getUniformLocation(prog, "u_time");

    var mouse = { x: -1, y: -1 };  // off-canvas: no glow until the cursor moves
    window.addEventListener("mousemove", function (e) {
      mouse.x = e.clientX / window.innerWidth;
      mouse.y = 1.0 - e.clientY / window.innerHeight;
    });

    function size() {
      var dpr = Math.min(window.devicePixelRatio || 1, 1.5);
      var w = Math.floor(window.innerWidth * dpr);
      var h = Math.floor(window.innerHeight * dpr);
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w; canvas.height = h;
      }
    }

    function frame(t) {
      size();
      gl.viewport(0, 0, canvas.width, canvas.height);
      gl.useProgram(prog);
      gl.bindBuffer(gl.ARRAY_BUFFER, buf);
      gl.enableVertexAttribArray(aPos);
      gl.vertexAttribPointer(aPos, 2, gl.FLOAT, false, 0, 0);
      gl.uniform2f(uRes, canvas.width, canvas.height);
      gl.uniform2f(uMouse, mouse.x, mouse.y);
      // wrap at 12h so float precision never decays on always-on dashboards
      gl.uniform1f(uTime, (t % 43200000) * 0.001);
      gl.drawArrays(gl.TRIANGLES, 0, 6);
      raf = requestAnimationFrame(frame);
    }

    var raf;

    // GPU reset / driver restart: stop cleanly, fall back to the plain void bg
    canvas.addEventListener("webglcontextlost", function (e) {
      e.preventDefault();
      cancelAnimationFrame(raf);
      canvas.remove();
    });

    var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduce) {
      var drawStatic = function () {
        size();
        gl.viewport(0, 0, canvas.width, canvas.height);
        gl.useProgram(prog);
        gl.bindBuffer(gl.ARRAY_BUFFER, buf);
        gl.enableVertexAttribArray(aPos);
        gl.vertexAttribPointer(aPos, 2, gl.FLOAT, false, 0, 0);
        gl.uniform2f(uRes, canvas.width, canvas.height);
        gl.uniform2f(uMouse, -1.0, -1.0);
        gl.uniform1f(uTime, 8.0); // a settled frame
        gl.drawArrays(gl.TRIANGLES, 0, 6);
      };
      drawStatic();
      window.addEventListener("resize", drawStatic); // else the frame stretches
    } else {
      raf = requestAnimationFrame(frame);
      // pause when tab hidden (rAF already halts; guard against drift on resume)
      document.addEventListener("visibilitychange", function () {
        if (document.hidden) { cancelAnimationFrame(raf); }
        else { cancelAnimationFrame(raf); raf = requestAnimationFrame(frame); }
      });
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
