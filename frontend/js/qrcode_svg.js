/* Pure Offline QR Code Model 2 SVG Generator (Versions 1-6 Level L, Byte Mode, Zero External Dependencies) */
window.LanApp = window.LanApp || {};

(function (ns) {
  const EXP = new Uint8Array(512);
  const LOG = new Uint8Array(256);
  (() => {
    let x = 1;
    for (let i = 0; i < 255; i++) {
      EXP[i] = x;
      LOG[x] = i;
      x <<= 1;
      if (x & 0x100) x ^= 0x11d;
    }
    for (let i = 255; i < 512; i++) EXP[i] = EXP[i - 255];
  })();

  function gfMul(a, b) {
    return a === 0 || b === 0 ? 0 : EXP[LOG[a] + LOG[b]];
  }

  function rsGeneratorPoly(ecLen) {
    let g = [1];
    for (let i = 0; i < ecLen; i++) {
      const next = new Array(g.length + 1).fill(0);
      const root = EXP[i];
      for (let j = 0; j < g.length; j++) {
        next[j] ^= g[j];
        next[j + 1] ^= gfMul(g[j], root);
      }
      g = next;
    }
    return g;
  }

  function rsRemainder(data, ecLen) {
    const gen = rsGeneratorPoly(ecLen);
    const res = new Array(data.length + ecLen).fill(0);
    for (let i = 0; i < data.length; i++) res[i] = data[i];
    for (let i = 0; i < data.length; i++) {
      const factor = res[i];
      if (factor !== 0) {
        for (let j = 0; j < gen.length; j++) {
          res[i + j] ^= gfMul(gen[j], factor);
        }
      }
    }
    return res.slice(data.length);
  }

  // Versions 1-6 ECC Level L: [version, size, totalData, ecPerBlock, blocks, alignPositions]
  const VERSIONS_L = [
    [1, 21, 19, 7, 1, []],
    [2, 25, 34, 10, 1, [6, 18]],
    [3, 29, 55, 15, 1, [6, 22]],
    [4, 33, 80, 20, 1, [6, 26]],
    [5, 37, 108, 26, 1, [6, 30]],
    [6, 41, 136, 18, 2, [6, 34]],
  ];

  // Format info 15-bit strings for Level L (01) and Mask 0..7 with BCH(15,5) + XOR 0x5412
  const FORMAT_L = [0x77c4, 0x72f3, 0x7daa, 0x789d, 0x662f, 0x6318, 0x6c41, 0x6976];

  function encodeMatrix(text) {
    const bytes = new TextEncoder().encode(String(text || ""));
    const spec = VERSIONS_L.find((v) => v[2] >= bytes.length + 2) || VERSIONS_L[VERSIONS_L.length - 1];
    const [ver, size, dataCap, ecLen, blocks, align] = spec;
    const usableLen = Math.min(bytes.length, dataCap - 2);

    const bits = [];
    const pushBits = (val, n) => {
      for (let i = n - 1; i >= 0; i--) bits.push((val >>> i) & 1);
    };
    pushBits(0b0100, 4); // Byte mode
    pushBits(usableLen, 8);
    for (let i = 0; i < usableLen; i++) pushBits(bytes[i], 8);
    for (let i = 0; i < 4 && bits.length < dataCap * 8; i++) bits.push(0);
    while (bits.length % 8 !== 0) bits.push(0);

    const codewords = [];
    for (let i = 0; i < bits.length; i += 8) {
      let b = 0;
      for (let j = 0; j < 8; j++) b = (b << 1) | bits[i + j];
      codewords.push(b);
    }
    const pads = [0xec, 0x11];
    let pi = 0;
    while (codewords.length < dataCap) {
      codewords.push(pads[pi % 2]);
      pi++;
    }

    const blockDataLen = Math.floor(dataCap / blocks);
    const dataBlocks = [];
    const ecBlocks = [];
    for (let b = 0; b < blocks; b++) {
      const slice = codewords.slice(b * blockDataLen, (b + 1) * blockDataLen);
      dataBlocks.push(slice);
      ecBlocks.push(rsRemainder(slice, ecLen));
    }

    const finalBytes = [];
    for (let i = 0; i < blockDataLen; i++) {
      for (let b = 0; b < blocks; b++) finalBytes.push(dataBlocks[b][i]);
    }
    for (let i = 0; i < ecLen; i++) {
      for (let b = 0; b < blocks; b++) finalBytes.push(ecBlocks[b][i]);
    }

    const grid = Array.from({ length: size }, () => new Int8Array(size).fill(-1));
    const isFunc = Array.from({ length: size }, () => new Uint8Array(size));

    const setFunc = (r, c, dark) => {
      if (r < 0 || r >= size || c < 0 || c >= size) return;
      grid[r][c] = dark ? 1 : 0;
      isFunc[r][c] = 1;
    };

    const drawFinder = (top, left) => {
      for (let dr = -1; dr <= 7; dr++) {
        for (let dc = -1; dc <= 7; dc++) {
          const r = top + dr;
          const c = left + dc;
          if (r < 0 || r >= size || c < 0 || c >= size) continue;
          const border = dr === -1 || dr === 7 || dc === -1 || dc === 7;
          const dark = !border && (dr === 0 || dr === 6 || dc === 0 || dc === 6 || (dr >= 2 && dr <= 4 && dc >= 2 && dc <= 4));
          setFunc(r, c, dark);
        }
      }
    };

    drawFinder(0, 0);
    drawFinder(0, size - 7);
    drawFinder(size - 7, 0);

    for (let i = 8; i < size - 8; i++) {
      setFunc(6, i, i % 2 === 0);
      setFunc(i, 6, i % 2 === 0);
    }
    setFunc(size - 8, 8, true); // Dark module

    if (align.length >= 2) {
      for (const ar of align) {
        for (const ac of align) {
          if (isFunc[ar][ac]) continue;
          for (let dr = -2; dr <= 2; dr++) {
            for (let dc = -2; dc <= 2; dc++) {
              setFunc(ar + dr, ac + dc, Math.max(Math.abs(dr), Math.abs(dc)) !== 1);
            }
          }
        }
      }
    }

    // Reserve format strips
    for (let i = 0; i <= 8; i++) {
      if (!isFunc[8][i]) isFunc[8][i] = 1;
      if (!isFunc[i][8]) isFunc[i][8] = 1;
      if (i < 8) {
        isFunc[8][size - 1 - i] = 1;
        isFunc[size - 1 - i][8] = 1;
      }
    }

    // Place final data bits
    const finalBits = [];
    for (const byte of finalBytes) {
      for (let i = 7; i >= 0; i--) finalBits.push((byte >>> i) & 1);
    }

    let bitIdx = 0;
    let upward = true;
    for (let col = size - 1; col >= 1; col -= 2) {
      if (col === 6) col--;
      for (let step = 0; step < size; step++) {
        const r = upward ? size - 1 - step : step;
        for (let dc = 0; dc < 2; dc++) {
          const c = col - dc;
          if (!isFunc[r][c]) {
            grid[r][c] = bitIdx < finalBits.length ? finalBits[bitIdx++] : 0;
          }
        }
      }
      upward = !upward;
    }

    // Evaluate Mask 0 vs 2 vs 4 cleanly (mask condition 0: (r+c)%2===0, etc.)
    const masks = [
      (r, c) => (r + c) % 2 === 0,
      (r) => r % 2 === 0,
      (_r, c) => c % 3 === 0,
      (r, c) => (r + c) % 3 === 0,
    ];
    let bestMask = 0;
    let bestScore = Infinity;
    for (let m = 0; m < masks.length; m++) {
      let darkCount = 0;
      for (let r = 0; r < size; r++) {
        for (let c = 0; c < size; c++) {
          const val = isFunc[r][c] ? grid[r][c] : grid[r][c] ^ (masks[m](r, c) ? 1 : 0);
          if (val) darkCount++;
        }
      }
      const ratioPenalty = Math.abs((darkCount * 100) / (size * size) - 50);
      if (ratioPenalty < bestScore) {
        bestScore = ratioPenalty;
        bestMask = m;
      }
    }

    for (let r = 0; r < size; r++) {
      for (let c = 0; c < size; c++) {
        if (!isFunc[r][c] && masks[bestMask](r, c)) grid[r][c] ^= 1;
      }
    }

    // Write format info
    const fmt = FORMAT_L[bestMask];
    for (let i = 0; i < 15; i++) {
      const bit = (fmt >>> i) & 1;
      if (i < 6) grid[i][8] = bit;
      else if (i < 8) grid[i + 1][8] = bit;
      else grid[size - 15 + i][8] = bit;

      if (i < 8) grid[8][size - 1 - i] = bit;
      else if (i < 9) grid[8][15 - i] = bit;
      else grid[8][14 - i] = bit;
    }

    return { size, grid, version: ver };
  }

  function renderSvg(text, px = 196) {
    const { size, grid } = encodeMatrix(text);
    const qz = 2;
    const total = size + qz * 2;
    let pathD = "";
    for (let r = 0; r < size; r++) {
      for (let c = 0; c < size; c++) {
        if (grid[r][c] === 1) {
          pathD += `M${c + qz},${r + qz}h1v1h-1z`;
        }
      }
    }
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${total} ${total}" width="${px}" height="${px}" shape-rendering="crispEdges" role="img" aria-label="Scannable Patient Summary QR Code"><rect width="${total}" height="${total}" rx="2" fill="#ffffff"/><path d="${pathD}" fill="#0f172a"/></svg>`;
  }

  ns.qrcode = { renderSvg };
})(window.LanApp);
