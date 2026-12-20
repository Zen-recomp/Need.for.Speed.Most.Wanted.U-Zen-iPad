// Draws the scan buffer into the window's drawable, letterboxed.
const char* kPresentSource = R"(
#include <metal_stdlib>
using namespace metal;
struct V { float4 pos [[position]]; float2 uv; };
vertex V present_vs(uint id [[vertex_id]]) {
    const float2 p = float2((id << 1) & 2, id & 2);
    V o;
    o.pos = float4(p * 2.0 - 1.0, 0.0, 1.0);
    o.uv = float2(p.x, 1.0 - p.y);
    return o;
}
// NFS_SHARPEN=0..1: AMD FSR1 RCAS (contrast-adaptive sharpening, no ringing on HUD edges), as the Vulkan present.
fragment float4 present_fs(V in [[stage_in]], texture2d<float> scan [[texture(0)]], sampler s [[sampler(0)]],
                           constant float& sharpness [[buffer(0)]]) {
    const float3 e = scan.sample(s, in.uv).rgb;
    if (sharpness <= 0.0) return float4(e, 1.0);
    const float2 inv = 1.0 / float2(scan.get_width(), scan.get_height());
    const float3 b = scan.sample(s, clamp(in.uv + float2(0.0, -inv.y), 0.0, 1.0)).rgb;
    const float3 d = scan.sample(s, clamp(in.uv + float2(-inv.x, 0.0), 0.0, 1.0)).rgb;
    const float3 f = scan.sample(s, clamp(in.uv + float2(inv.x, 0.0), 0.0, 1.0)).rgb;
    const float3 h = scan.sample(s, clamp(in.uv + float2(0.0, inv.y), 0.0, 1.0)).rgb;
    const float3 mn = min(min(b, d), min(f, h)), mx = max(max(b, d), max(f, h));
    const float3 mn2 = min(mn, e), mx2 = max(mx, e);
    const float3 hit_min = mn2 / (4.0 * mx2 + 1e-5);
    const float3 hit_max = (1.0 - mx2) / (4.0 * mn2 - 4.0 - 1e-5);
    const float3 lobe_rgb = max(-hit_min, hit_max);
    const float lobe = max(-0.1875, min(max(lobe_rgb.r, max(lobe_rgb.g, lobe_rgb.b)), 0.0)) * sharpness;
    return float4(clamp((lobe * (b + d + f + h) + e) / (4.0 * lobe + 1.0), 0.0, 1.0), 1.0);
}

// NFS_AA=fxaa: FXAA 3.11 Quality at render resolution (before upscaling), as the Vulkan present's compute pass.
// Reads the game's TV target, writes the scan image.
float fxaa_luma(float3 c) { return dot(c, float3(0.299, 0.587, 0.114)); }
float fxaa_l(texture2d<float, access::sample> t, sampler s, float2 p) { return fxaa_luma(t.sample(s, p, level(0)).rgb); }
kernel void fxaa_cs(texture2d<float, access::sample> src [[texture(0)]], texture2d<float, access::write> dst [[texture(1)]],
                    sampler smp [[sampler(0)]], constant uint4& size [[buffer(0)]], uint2 xy [[thread_position_in_grid]]) {
    if (xy.x >= size.x || xy.y >= size.y) return;
    const float2 inv = 1.0 / float2(size.zw);
    const float2 uv = (float2(xy) + 0.5) * inv;
    const float3 rgb_m = src.sample(smp, uv, level(0)).rgb;
    const float lm = fxaa_luma(rgb_m);
    const float ln = fxaa_l(src, smp, uv + float2(0.0, -inv.y)), ls = fxaa_l(src, smp, uv + float2(0.0, inv.y));
    const float lw = fxaa_l(src, smp, uv + float2(-inv.x, 0.0)), le = fxaa_l(src, smp, uv + float2(inv.x, 0.0));
    const float lmin = min(lm, min(min(ln, ls), min(lw, le))), lmax = max(lm, max(max(ln, ls), max(lw, le)));
    const float lrange = lmax - lmin;
    if (lrange < max(0.0833, lmax * 0.166)) { dst.write(float4(rgb_m, 1.0), xy); return; }
    const float lnw = fxaa_l(src, smp, uv + float2(-inv.x, -inv.y)), lne = fxaa_l(src, smp, uv + float2(inv.x, -inv.y));
    const float lsw = fxaa_l(src, smp, uv + float2(-inv.x, inv.y)), lse = fxaa_l(src, smp, uv + float2(inv.x, inv.y));
    const float lns = ln + ls, lwe = lw + le;
    const float edge_h = abs(-2.0 * lw + lnw + lsw) + abs(-2.0 * lm + lns) * 2.0 + abs(-2.0 * le + lne + lse);
    const float edge_v = abs(-2.0 * ln + lnw + lne) + abs(-2.0 * lm + lwe) * 2.0 + abs(-2.0 * ls + lsw + lse);
    const bool horiz = edge_h >= edge_v;
    const float l1 = horiz ? ln : lw, l2 = horiz ? ls : le;
    const float g1 = abs(l1 - lm), g2 = abs(l2 - lm);
    const bool first_steep = g1 >= g2;
    const float g_scaled = 0.25 * max(g1, g2);
    float step_len = horiz ? inv.y : inv.x;
    float l_local_avg;
    if (first_steep) { step_len = -step_len; l_local_avg = 0.5 * (l1 + lm); }
    else l_local_avg = 0.5 * (l2 + lm);
    float2 cur = uv;
    if (horiz) cur.y += step_len * 0.5; else cur.x += step_len * 0.5;
    const float2 off = horiz ? float2(inv.x, 0.0) : float2(0.0, inv.y);
    const float steps[5] = {1.0, 1.5, 2.0, 4.0, 12.0};
    float2 uv1 = cur - off, uv2 = cur + off;
    float d1 = fxaa_l(src, smp, uv1) - l_local_avg, d2 = fxaa_l(src, smp, uv2) - l_local_avg;
    bool done1 = abs(d1) >= g_scaled, done2 = abs(d2) >= g_scaled;
    for (int i = 0; i < 5 && !(done1 && done2); ++i) {
        if (!done1) { uv1 -= off * steps[i]; d1 = fxaa_l(src, smp, uv1) - l_local_avg; done1 = abs(d1) >= g_scaled; }
        if (!done2) { uv2 += off * steps[i]; d2 = fxaa_l(src, smp, uv2) - l_local_avg; done2 = abs(d2) >= g_scaled; }
    }
    const float dist1 = horiz ? (uv.x - uv1.x) : (uv.y - uv1.y);
    const float dist2 = horiz ? (uv2.x - uv.x) : (uv2.y - uv.y);
    const bool dir1 = dist1 < dist2;
    const float dist_min = min(dist1, dist2), span = max(dist1 + dist2, 1e-6);
    const bool good_span = ((dir1 ? d1 : d2) < 0.0) != (lm < l_local_avg);
    const float pix_off = good_span ? (0.5 - dist_min / span) : 0.0;
    const float l_avg = (2.0 * (lns + lwe) + (lnw + lne + lsw + lse)) * (1.0 / 12.0);
    const float sub1 = clamp(abs(l_avg - lm) / lrange, 0.0, 1.0);
    const float sub2 = (-2.0 * sub1 + 3.0) * sub1 * sub1;
    const float final_off = max(pix_off, sub2 * sub2 * 0.50);
    float2 fuv = uv;
    if (horiz) fuv.y += final_off * step_len; else fuv.x += final_off * step_len;
    dst.write(float4(src.sample(smp, fuv, level(0)).rgb, 1.0), xy);
}
)";

#if __has_include(<MetalFX/MetalFX.h>)
id<MTLTexture> make_private_tex(id<MTLDevice> dev, MTLPixelFormat fmt, uint32_t w, uint32_t h, MTLTextureUsage usage) {
    MTLTextureDescriptor* td = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:fmt
                                                                                  width:w
                                                                                 height:h
                                                                              mipmapped:NO];
    td.storageMode = MTLStorageModePrivate;
    td.usage = usage;
    return [dev newTextureWithDescriptor:td];
}

bool blit_copy_2d(id<MTLCommandBuffer> cb, id<MTLTexture> src, id<MTLTexture> dst, uint32_t w, uint32_t h) {
    id<MTLBlitCommandEncoder> blit = [cb blitCommandEncoder];
    if (!blit) return false;
    [blit copyFromTexture:src
              sourceSlice:0
              sourceLevel:0
             sourceOrigin:MTLOriginMake(0, 0, 0)
               sourceSize:MTLSizeMake(w, h, 1)
                toTexture:dst
         destinationSlice:0
         destinationLevel:0
        destinationOrigin:MTLOriginMake(0, 0, 0)];
    [blit endEncoding];
    return true;
}

#endif

#if HAVE_METALFX_INTERP
struct MvUniforms {
    float row0[4];
    float row1[4];
    float row2[4];
    float row3[4];
    uint32_t width;
    uint32_t height;
    uint32_t clip_space_dx;
    uint32_t depth_reversed;
    float near_plane;
    float far_plane;
    float near_damp;
    uint32_t src_height;
};

// 4x4 matrix inverse in double precision (Gauss-Jordan with partial pivoting).
bool invert_mat4(const float src[16], double inv[16]) {
    double a[4][8]{};
    for (int r = 0; r < 4; ++r) {
        for (int c = 0; c < 4; ++c) a[r][c] = static_cast<double>(src[r * 4 + c]);
        a[r][4 + r] = 1.0;
    }
    for (int col = 0; col < 4; ++col) {
        int piv = col;
        double best = std::fabs(a[col][col]);
        for (int r = col + 1; r < 4; ++r) {
            const double v = std::fabs(a[r][col]);
            if (v > best) {
                best = v;
                piv = r;
            }
        }
        if (best < 1e-12) return false;
        if (piv != col) {
            for (int c = 0; c < 8; ++c) std::swap(a[col][c], a[piv][c]);
        }
        const double inv_p = 1.0 / a[col][col];
        for (int c = col; c < 8; ++c) a[col][c] *= inv_p;
        for (int r = 0; r < 4; ++r) {
            if (r == col) continue;
            const double f = a[r][col];
            if (f == 0.0) continue;
            for (int c = col; c < 8; ++c) a[r][c] -= f * a[col][c];
        }
    }
    for (int r = 0; r < 4; ++r) {
        for (int c = 0; c < 4; ++c) inv[r * 4 + c] = a[r][4 + c];
    }
    return true;
}

// Row-vector reprojection matrix M = inv(cur_vp) * prev_vp so prev_clip = cur_clip * M.
bool build_reproj_matrix(const float cur_vp[16], const float prev_vp[16], MvUniforms& u) {
    double inv_cur[16];
    if (!invert_mat4(cur_vp, inv_cur)) return false;
    float out[16];
    for (int r = 0; r < 4; ++r) {
        for (int c = 0; c < 4; ++c) {
            double s = 0.0;
            for (int k = 0; k < 4; ++k) s += inv_cur[r * 4 + k] * static_cast<double>(prev_vp[k * 4 + c]);
            if (!std::isfinite(s)) return false;
            out[r * 4 + c] = static_cast<float>(s);
        }
    }
    std::memcpy(u.row0, &out[0], 16);
    std::memcpy(u.row1, &out[4], 16);
    std::memcpy(u.row2, &out[8], 16);
    std::memcpy(u.row3, &out[12], 16);
    return true;
}

static const char* kInterpShadersMsl = R"MSL(
#include <metal_stdlib>
using namespace metal;

struct MvUniforms {
    float4 row0;
    float4 row1;
    float4 row2;
    float4 row3;
    uint width;
    uint height;
    uint clip_space_dx;
    uint depth_reversed;
    float near_plane;
    float far_plane;
    float near_damp;
    uint src_height;
};

vertex float4 nfs_depth_vs(uint vid [[vertex_id]]) {
    float2 p = float2((vid == 1u) ? 3.0f : -1.0f, (vid == 2u) ? 3.0f : -1.0f);
    return float4(p, 0.0f, 1.0f);
}

fragment float4 nfs_resample_fs(float4 pos [[position]],
                                texture2d<float, access::sample> src [[texture(0)]],
                                constant float2& inv_dst [[buffer(0)]]) {
    constexpr sampler lin(coord::normalized, address::clamp_to_edge, filter::linear);
    return src.sample(lin, pos.xy * inv_dst);
}

struct DepthOut {
    float d [[depth(any)]];
};

fragment DepthOut nfs_depth_fs(float4 pos [[position]],
                               depth2d<float, access::read> src_depth [[texture(0)]],
                               constant MvUniforms& u [[buffer(0)]]) {
    const uint sw = src_depth.get_width();
    const uint sh = src_depth.get_height();
    const uint full_h = max(u.src_height, 1u);
    const uint sx = min(uint(pos.x * float(sw) / max(1.0f, float(u.width))), sw - 1u);
    float d = 1.0f;
    if (sh < full_h && (full_h - sh) <= 64u) {
        // NFS MW U renders 704 active rows centered in a 720-row scan buffer (8-line bars).
        const float src_y = pos.y * float(full_h) / max(1.0f, float(u.height));
        const float bar = float(full_h - sh) * 0.5f;
        const int sy = int(floor(src_y - bar));
        if (sy >= 0 && sy < int(sh)) d = src_depth.read(uint2(sx, uint(sy)));
    } else {
        const uint sy = min(uint(pos.y * float(sh) / max(1.0f, float(u.height))), sh - 1u);
        d = src_depth.read(uint2(sx, sy));
    }
    DepthOut o;
    o.d = saturate(d);
    return o;
}

kernel void nfs_mv_cs(depth2d<float, access::read> depth_tex [[texture(0)]],
                      texture2d<float, access::write> motion_tex [[texture(1)]],
                      constant MvUniforms& u [[buffer(0)]],
                      uint2 gid [[thread_position_in_grid]]) {
    if (gid.x >= u.width || gid.y >= u.height) return;
    const float d = depth_tex.read(gid);
    const float u_cur = (float(gid.x) + 0.5f) / float(u.width);
    const float v_cur = (float(gid.y) + 0.5f) / float(u.height);
    const float ndc_x = u_cur * 2.0f - 1.0f;
    const float ndc_y = 1.0f - v_cur * 2.0f;
    const float ndc_z = (u.clip_space_dx != 0u) ? d : (d * 2.0f - 1.0f);
    const float4 prev_clip = u.row0 * ndc_x + u.row1 * ndc_y + u.row2 * ndc_z + u.row3;
    float2 mv = float2(0.0f);
    if (abs(prev_clip.w) > 1e-6f) {
        const float2 prev_ndc = prev_clip.xy / prev_clip.w;
        const float prev_u = prev_ndc.x * 0.5f + 0.5f;
        const float prev_v = 0.5f - prev_ndc.y * 0.5f;
        // MetalFX backward motion vectors in pixels: previous_pixel - current_pixel.
        mv = float2((prev_u - u_cur) * float(u.width), (prev_v - v_cur) * float(u.height));
        const float2 lim = float2(float(u.width), float(u.height));
        mv = clamp(mv, -lim, lim);
        if (!isfinite(mv.x) || !isfinite(mv.y)) mv = float2(0.0f);
    }
    if (u.near_damp > 0.0f) {
        const float d_std = (u.depth_reversed != 0u) ? (1.0f - d) : d;
        const float n = u.near_plane;
        const float f = u.far_plane;
        float z_view;
        if (u.clip_space_dx != 0u) {
            z_view = (n * f) / max(1e-5f, f - d_std * (f - n));
        } else {
            const float z_ndc = d_std * 2.0f - 1.0f;
            z_view = (2.0f * n * f) / max(1e-5f, f + n - z_ndc * (f - n));
        }
        // Smoothly damp false radial camera MVs on the chase-cam player car (z <= near_damp m)
        // from 0 at <= 0.70*near_damp up to 1 at >= near_damp.
        mv *= smoothstep(u.near_damp * 0.70f, u.near_damp, z_view);
    }
    motion_tex.write(float4(mv, 0.0f, 0.0f), gid);
}
)MSL";

void copy_or_resample_2d(id<MTLCommandBuffer> cb, id<MTLRenderPipelineState> resample_pso, id<MTLTexture> src,
                         id<MTLTexture> dst) {
    if (src.width == dst.width && src.height == dst.height) {
        blit_copy_2d(cb, src, dst, static_cast<uint32_t>(dst.width), static_cast<uint32_t>(dst.height));
        return;
    }
    if (resample_pso == nil) return;
    MTLRenderPassDescriptor* rpd = [MTLRenderPassDescriptor renderPassDescriptor];
    rpd.colorAttachments[0].texture = dst;
    rpd.colorAttachments[0].loadAction = MTLLoadActionDontCare;
    rpd.colorAttachments[0].storeAction = MTLStoreActionStore;
    id<MTLRenderCommandEncoder> ren = [cb renderCommandEncoderWithDescriptor:rpd];
    [ren setRenderPipelineState:resample_pso];
    [ren setFragmentTexture:src atIndex:0];
    const float inv_dst[2] = {1.0f / static_cast<float>(dst.width), 1.0f / static_cast<float>(dst.height)};
    [ren setFragmentBytes:inv_dst length:sizeof(inv_dst) atIndex:0];
    [ren drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
    [ren endEncoding];
}

#endif

