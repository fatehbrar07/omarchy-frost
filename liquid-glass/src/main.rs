//! Offscreen Apple-style Liquid Glass renderer for Omarchy Frost.
//! Powered by SaMaili/liquid-glass-renderer (`liquid-glass-core`, MIT).
use image::{Rgba, RgbaImage, imageops::FilterType};
use liquid_glass_core::{
    Renderer,
    frame::Frame,
    glyph::{FontRef, FontRun, GlyphField, GlyphMaterial, Setting},
    material::{
        BackgroundStyle,
        recipe::{RecipeRole, SdrRecipe},
        spec::Dimensions,
    },
    overlay::Appearance,
    raster::{Scale, Viewport},
    scene::{Backdrop, Group, MaterialKind, Shape},
    shape::{Rectangle, affine_rectangle},
};
use std::{error::Error, fs, path::Path, path::PathBuf};

type Result<T> = std::result::Result<T, Box<dyn Error>>;

#[derive(Clone, Copy)]
struct ProfileSpec {
    diffusion_regular: f32,
    diffusion_clear: f32,
    diffusion_dock: f32,
    refraction_gain: f64,
    tint_alpha: f32,
}

fn profile_spec(name: &str) -> Result<ProfileSpec> {
    match name {
        "mist" => Ok(ProfileSpec {
            diffusion_regular: 0.18,
            diffusion_clear: 0.04,
            diffusion_dock: 0.06,
            refraction_gain: 1.45,
            tint_alpha: 0.04,
        }),
        "frost" => Ok(ProfileSpec {
            diffusion_regular: 0.34,
            diffusion_clear: 0.12,
            diffusion_dock: 0.14,
            refraction_gain: 1.30,
            tint_alpha: 0.09,
        }),
        "ink" => Ok(ProfileSpec {
            diffusion_regular: 0.56,
            diffusion_clear: 0.24,
            diffusion_dock: 0.28,
            refraction_gain: 1.05,
            tint_alpha: 0.20,
        }),
        other => Err(format!("unknown profile '{other}' (expected mist, frost, or ink)").into()),
    }
}

fn parse_appearance(name: &str) -> Result<Appearance> {
    match name {
        "dark" => Ok(Appearance::Dark),
        "light" => Ok(Appearance::Light),
        other => Err(format!("unknown theme '{other}' (expected dark or light)").into()),
    }
}

fn parse_role(name: &str) -> Result<RecipeRole> {
    match name {
        "dock" => Ok(RecipeRole::Dock),
        "regular" => Ok(RecipeRole::Regular),
        "clear" => Ok(RecipeRole::Clear),
        "popover" => Ok(RecipeRole::Popover),
        "icons" | "app-icons" => Ok(RecipeRole::AppIcons),
        other => Err(format!("unknown role '{other}'").into()),
    }
}

fn parse_scale(raw: &str) -> Result<Scale> {
    match raw {
        "1" => Ok(Scale::One),
        "2" => Ok(Scale::Two),
        other => Err(format!("scale must be 1 or 2, got '{other}'").into()),
    }
}

fn default_font() -> Option<PathBuf> {
    for candidate in [
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    ] {
        let p = PathBuf::from(candidate);
        if p.is_file() {
            return Some(p);
        }
    }
    None
}

fn flag_value(args: &[String], name: &str) -> Option<String> {
    args.windows(2).find(|w| w[0] == name).map(|w| w[1].clone())
}

fn load_backdrop(viewport: Viewport, wallpaper: &Path) -> Result<Vec<[f32; 4]>> {
    let size = viewport.pixels();
    let img = image::open(wallpaper)?
        .resize_to_fill(size.width, size.height, FilterType::Triangle)
        .into_rgb8();
    // GL / liquid-glass-core stores pixels bottom-up.
    Ok(img
        .rows()
        .rev()
        .flatten()
        .map(|p| {
            let [r, g, b] = p.0.map(|byte| f32::from(byte) / 255.0);
            [r, g, b, 1.0]
        })
        .collect())
}

fn rect_shape(viewport: Viewport, x: f64, y: f64, w: f64, h: f64, r: f64) -> Result<Shape<'static>> {
    Ok(affine_rectangle(
        viewport,
        Rectangle {
            origin: [x, y],
            size: [w, h],
            radii: [r; 4],
            continuous: true,
        },
        [1.0, 0.0, 0.0, 1.0, 0.0, 0.0],
    )?)
}

fn shape_text(
    viewport: Viewport,
    font: FontRef<'_>,
    text: &str,
    center_x: f32,
    baseline_y: f32,
    point_size: f32,
    max_width: f32,
    tabular: bool,
) -> Result<GlyphField> {
    let features: &[Setting<u16>] = if tabular {
        &[Setting::from(("tnum", 1u16))]
    } else {
        &[]
    };
    let mut run = FontRun::new(font, text, [0.0, baseline_y], point_size);
    run.features = features;
    let (mut glyphs, mut width) = run.shape()?;
    if width > max_width && width > 0.0 {
        run.point_size *= max_width / width;
        (glyphs, width) = run.shape()?;
    }
    let left = center_x - width / 2.0;
    for glyph in &mut glyphs {
        glyph.position[0] += left;
    }
    Ok(GlyphField::from_positioned(viewport, font, run.point_size, &[], &glyphs)?)
}

fn overlay_glyph_tint(
    pixels: &mut [[f32; 4]],
    viewport: Viewport,
    field: Shape<'_>,
    tone: [f32; 3],
    opacity: f32,
) {
    let Shape::Field(sdf) = field else { return };
    let scale = viewport.scale().factor() as f32;
    for (i, px) in pixels.iter_mut().enumerate() {
        let cov = (0.5 - sdf.rgba[i * 4] * scale).clamp(0.0, 1.0) * opacity;
        if cov > 0.0 {
            for c in 0..3 {
                px[c] = px[c] + (tone[c] - px[c]) * cov;
            }
        }
    }
}

fn save_frame(path: &Path, viewport: Viewport, pixels: &[[f32; 4]], mask_rect: Option<(f64, f64, f64, f64, f64)>) -> Result<()> {
    let size = viewport.pixels();
    let scale = f64::from(viewport.scale().factor());
    let mut image = RgbaImage::new(size.width, size.height);
    for (x, y, out) in image.enumerate_pixels_mut() {
        let by = size.height - y - 1;
        let idx = (by * size.width + x) as usize;
        let src = pixels[idx];
        let mut alpha = src[3].clamp(0.0, 1.0);
        if let Some((rx, ry, rw, rh, rad)) = mask_rect {
            let px = (f64::from(x) + 0.5) / scale;
            let py = (f64::from(by) + 0.5) / scale;
            let cx = rx + rw / 2.0;
            let cy = ry + rh / 2.0;
            let qx = (px - cx).abs() - (rw / 2.0 - rad);
            let qy = (py - cy).abs() - (rh / 2.0 - rad);
            let d = qx.max(0.0).hypot(qy.max(0.0)) + qx.max(qy).min(0.0) - rad;
            alpha *= (0.5 - d * scale).clamp(0.0, 1.0) as f32;
        }
        let to_u8 = |v: f32| (v.clamp(0.0, 1.0) * 255.0).round() as u8;
        *out = Rgba([to_u8(src[0]), to_u8(src[1]), to_u8(src[2]), to_u8(alpha)]);
    }
    if let Some(parent) = path.parent() && !parent.as_os_str().is_empty() {
        fs::create_dir_all(parent)?;
    }
    image.save(path)?;
    Ok(())
}

fn apply_rim_highlight(
    pixels: &mut [[f32; 4]],
    viewport: Viewport,
    rect: (f64, f64, f64, f64, f64),
    strength: f32,
) {
    let size = viewport.pixels();
    let scale = f64::from(viewport.scale().factor());
    let (rx, ry, rw, rh, rad) = rect;
    let cx = rx + rw / 2.0;
    let cy = ry + rh / 2.0;
    for by in 0..size.height {
        let py = (f64::from(by) + 0.5) / scale;
        if py < ry - 2.0 || py > ry + rh + 2.0 {
            continue;
        }
        let v = ((py - ry) / rh).clamp(0.0, 1.0) as f32;
        // Bright specular key lobe at upper-left, softer bounce rim at lower-right.
        for x in 0..size.width {
            let px = (f64::from(x) + 0.5) / scale;
            if px < rx - 2.0 || px > rx + rw + 2.0 {
                continue;
            }
            let qx = (px - cx).abs() - (rw / 2.0 - rad);
            let qy = (py - cy).abs() - (rh / 2.0 - rad);
            let d = qx.max(0.0).hypot(qy.max(0.0)) + qx.max(qy).min(0.0) - rad;
            let rim = (1.0 - (d + 0.55).abs() / 0.85).max(0.0) as f32;
            if rim > 0.0 {
                let u = ((px - rx) / rw).clamp(0.0, 1.0) as f32;
                let top_left = (v * 0.85 + (1.0 - u) * 0.35).clamp(0.0, 1.0).powf(1.6);
                let bot_right = ((1.0 - v) * 0.75 + u * 0.35).clamp(0.0, 1.0).powf(2.0) * 0.55;
                let edge = rim * (0.14 + 0.86 * (top_left + bot_right).min(1.0)) * strength;
                let tone = [
                    0.96 + 0.04 * (1.0 - u),
                    0.94 + 0.04 * top_left,
                    0.98 + 0.02 * u,
                ];
                let idx = (by * size.width + x) as usize;
                for c in 0..3 {
                    pixels[idx][c] = (pixels[idx][c] + (tone[c] - pixels[idx][c]) * edge).clamp(0.0, 1.0);
                }
            }
        }
    }
}

fn tint_for(appearance: Appearance, alpha: f32) -> [f32; 4] {
    match appearance {
        Appearance::Dark => [0.10, 0.09, 0.14, alpha],
        Appearance::Light => [0.97, 0.96, 1.0, alpha],
    }
}

fn cmd_showcase(args: &[String]) -> Result<()> {
    let wallpaper = PathBuf::from(
        flag_value(args, "--wallpaper").ok_or("--wallpaper PATH is required")?,
    );
    let out = PathBuf::from(flag_value(args, "--out").ok_or("--out PATH is required")?);
    let profile_name = flag_value(args, "--profile").unwrap_or_else(|| "frost".into());
    let theme_name = flag_value(args, "--theme").unwrap_or_else(|| "dark".into());
    let width: u32 = flag_value(args, "--width").unwrap_or_else(|| "1280".into()).parse()?;
    let height: u32 = flag_value(args, "--height").unwrap_or_else(|| "720".into()).parse()?;
    let scale = parse_scale(&flag_value(args, "--scale").unwrap_or_else(|| "1".into()))?;
    let time_str = flag_value(args, "--time").unwrap_or_else(|| "19:42".into());
    let date_str = flag_value(args, "--date").unwrap_or_else(|| "FROST LIQUID  ·  OMARCHY".into());
    let font_path = flag_value(args, "--font")
        .map(PathBuf::from)
        .or_else(default_font)
        .ok_or("no sans-serif TTF font found; pass --font PATH")?;

    let spec = profile_spec(&profile_name)?;
    let appearance = parse_appearance(&theme_name)?;
    let viewport = Viewport::new(width, height, scale)?;
    let w = f64::from(width);
    let h = f64::from(height);
    let font_data = fs::read(font_path)?;
    let font = FontRef::from_index(&font_data, 0).ok_or("unsupported font file")?;

    let mut frame = Frame::new(viewport, load_backdrop(viewport, &wallpaper)?)?;
    let mut renderer = Renderer::new(viewport.pixels())?;

    let bg_style = |gain| BackgroundStyle {
        refraction_gain: gain,
        key_fill_amount: None,
    };

    // 1. Top menu bar capsule (Regular)
    let bar_w = (w - 40.0).min(1160.0);
    let bar_x = (w - bar_w) / 2.0;
    let bar_h = 38.0;
    let bar_y = h - 18.0 - bar_h;
    let bar_shape = rect_shape(viewport, bar_x, bar_y, bar_w, bar_h, 19.0)?;
    let bar_mat = SdrRecipe {
        role: RecipeRole::Regular,
        appearance,
        dimensions: Dimensions { minimum: Some(bar_h), largest_area_minimum: Some(bar_h) },
        diffusion: spec.diffusion_regular,
        tint: Some(tint_for(appearance, spec.tint_alpha)),
        style: bg_style(spec.refraction_gain),
    }
    .build(viewport)?;

    // 2. Clear Liquid Glass clock card (top-left) + real refracting GlyphField digits
    let clock_x = 64.0;
    let clock_w = 420.0;
    let clock_h = 188.0;
    let clock_y = bar_y - 42.0 - clock_h;
    let clock_shape = rect_shape(viewport, clock_x, clock_y, clock_w, clock_h, 34.0)?;
    let clock_mat = SdrRecipe {
        role: RecipeRole::Clear,
        appearance,
        dimensions: Dimensions { minimum: Some(clock_h), largest_area_minimum: Some(clock_h) },
        diffusion: spec.diffusion_clear,
        tint: Some(tint_for(appearance, spec.tint_alpha * 0.65)),
        style: bg_style(spec.refraction_gain),
    }
    .build(viewport)?;

    // Clock text sits cleanly inside the clock card (bottom-up coords).
    let clock_digits = shape_text(
        viewport,
        font,
        &time_str,
        (clock_x + clock_w / 2.0) as f32,
        (clock_y + 52.0) as f32,
        104.0,
        (clock_w - 52.0) as f32,
        true,
    )?;
    let digits_mat = GlyphMaterial {
        stroke_width: 10.0,
        frost: 0.12,
        tint: Some(match appearance {
            Appearance::Dark => [0.98, 0.96, 1.0, 0.38],
            Appearance::Light => [0.16, 0.14, 0.22, 0.28],
        }),
        ..GlyphMaterial::default()
    }
    .prepare(viewport)?;
    let clock_label = shape_text(
        viewport,
        font,
        &date_str,
        (clock_x + clock_w / 2.0) as f32,
        (clock_y + 152.0) as f32,
        13.0,
        (clock_w - 48.0) as f32,
        false,
    )?;

    // 3. Control Center card (top-right) with SDF-united toggle pills
    let cc_w = 340.0;
    let cc_h = 266.0;
    let cc_x = w - 64.0 - cc_w;
    let cc_y = bar_y - 42.0 - cc_h;
    let cc_shape = rect_shape(viewport, cc_x, cc_y, cc_w, cc_h, 30.0)?;
    let cc_mat = SdrRecipe {
        role: RecipeRole::Regular,
        appearance,
        dimensions: Dimensions { minimum: Some(cc_h), largest_area_minimum: Some(cc_w) },
        diffusion: spec.diffusion_regular,
        tint: Some(tint_for(appearance, spec.tint_alpha * 1.15)),
        style: bg_style(spec.refraction_gain),
    }
    .build(viewport)?;

    // Pair of proximate pills inside Control Center merged via sdfUnion (smoothness > 0)
    let pill_w = 136.0;
    let pill_h = 56.0;
    let pill_y_top = cc_y + cc_h - 24.0 - pill_h;
    let pill_y_bot = pill_y_top - 16.0 - pill_h;
    let union_pills = vec![
        rect_shape(viewport, cc_x + 24.0, pill_y_top, pill_w, pill_h, 28.0)?,
        rect_shape(viewport, cc_x + 24.0 + pill_w + 18.0, pill_y_top, pill_w, pill_h, 28.0)?,
        rect_shape(viewport, cc_x + 24.0, pill_y_bot, pill_w * 2.0 + 18.0, pill_h, 28.0)?,
    ];
    let slider_shape = rect_shape(viewport, cc_x + 24.0, cc_y + 26.0, cc_w - 48.0, 56.0, 28.0)?;
    let pill_mat = SdrRecipe {
        role: RecipeRole::Clear,
        appearance,
        dimensions: Dimensions { minimum: Some(pill_h), largest_area_minimum: Some(pill_w) },
        diffusion: spec.diffusion_clear * 0.8,
        tint: Some([0.94, 0.77, 0.65, 0.16]),
        style: BackgroundStyle { refraction_gain: spec.refraction_gain * 1.1, key_fill_amount: None },
    }
    .build(viewport)?;

    // 4. Floating Spotlight / Search capsule positioned across the horizon line
    let spot_w = 560.0;
    let spot_h = 72.0;
    let spot_x = (w - spot_w) / 2.0;
    let spot_y = 180.0;
    let spot_shape = rect_shape(viewport, spot_x, spot_y, spot_w, spot_h, 36.0)?;
    let spot_mat = SdrRecipe {
        role: RecipeRole::Clear,
        appearance,
        dimensions: Dimensions { minimum: Some(spot_h), largest_area_minimum: Some(spot_h) },
        diffusion: spec.diffusion_clear * 0.75,
        tint: Some(tint_for(appearance, spec.tint_alpha * 0.55)),
        style: BackgroundStyle { refraction_gain: spec.refraction_gain * 1.15, key_fill_amount: None },
    }
    .build(viewport)?;
    let spot_label = shape_text(
        viewport,
        font,
        "Ask Hermes  ·  Search apps & files",
        (spot_x + spot_w / 2.0) as f32,
        (spot_y + 29.0) as f32,
        20.0,
        (spot_w - 64.0) as f32,
        false,
    )?;

    // 5. Floating Liquid Glass Dock shelf (Dock) + 6 App Icon squircles (AppIcons)
    let icon_count = 6usize;
    let icon_size = 58.0;
    let icon_gap = 16.0;
    let dock_pad_x = 20.0;
    let dock_w = icon_count as f64 * icon_size + (icon_count - 1) as f64 * icon_gap + dock_pad_x * 2.0;
    let dock_h = 86.0;
    let dock_x = (w - dock_w) / 2.0;
    let dock_y = 26.0;
    let dock_shape = rect_shape(viewport, dock_x, dock_y, dock_w, dock_h, 28.0)?;
    let dock_mat = SdrRecipe {
        role: RecipeRole::Dock,
        appearance,
        dimensions: Dimensions { minimum: Some(dock_h), largest_area_minimum: Some(dock_h) },
        diffusion: spec.diffusion_dock,
        tint: Some(tint_for(appearance, spec.tint_alpha * 0.85)),
        style: bg_style(spec.refraction_gain),
    }
    .build(viewport)?;

    let icon_tints: [[f32; 4]; 6] = [
        [0.58, 0.68, 1.00, 0.18], // periwinkle apps
        [0.10, 0.08, 0.16, 0.22], // smoked terminal
        [0.48, 0.86, 0.68, 0.18], // mint browser
        [0.78, 0.58, 1.00, 0.18], // lavender settings
        [1.00, 0.72, 0.52, 0.20], // champagne music
        [1.00, 0.56, 0.66, 0.18], // rose notes
    ];
    let mut icon_shapes = Vec::with_capacity(icon_count);
    let mut icon_mats = Vec::with_capacity(icon_count);
    for (i, tint) in icon_tints.into_iter().enumerate() {
        let ix = dock_x + dock_pad_x + i as f64 * (icon_size + icon_gap);
        let iy = dock_y + (dock_h - icon_size) / 2.0;
        icon_shapes.push(rect_shape(viewport, ix, iy, icon_size, icon_size, 15.0)?);
        icon_mats.push(
            SdrRecipe {
                role: RecipeRole::Clear,
                appearance,
                dimensions: Dimensions { minimum: Some(icon_size), largest_area_minimum: Some(icon_size) },
                diffusion: 0.04,
                tint: Some(tint),
                style: bg_style(spec.refraction_gain * 1.1),
            }
            .build(viewport)?,
        );
    }

    // Pass 1: primary glass surfaces over the raw wallpaper
    frame.render_groups(
        &mut renderer,
        Backdrop::Current,
        &[
            Group {
                shapes: std::slice::from_ref(&bar_shape),
                shape_tags: &[],
                tints: &[],
                material: bar_mat.material.material(MaterialKind::All)?,
                opacity: 1.0,
                smoothness: 0.0,
                blur_levels: bar_mat.blur_levels,
            },
            Group {
                shapes: std::slice::from_ref(&clock_shape),
                shape_tags: &[],
                tints: &[],
                material: clock_mat.material.material(MaterialKind::All)?,
                opacity: 1.0,
                smoothness: 0.0,
                blur_levels: clock_mat.blur_levels,
            },
            Group {
                shapes: std::slice::from_ref(&cc_shape),
                shape_tags: &[],
                tints: &[],
                material: cc_mat.material.material(MaterialKind::All)?,
                opacity: 1.0,
                smoothness: 0.0,
                blur_levels: cc_mat.blur_levels,
            },
            Group {
                shapes: std::slice::from_ref(&spot_shape),
                shape_tags: &[],
                tints: &[],
                material: spot_mat.material.material(MaterialKind::All)?,
                opacity: 1.0,
                smoothness: 0.0,
                blur_levels: spot_mat.blur_levels,
            },
            Group {
                shapes: std::slice::from_ref(&dock_shape),
                shape_tags: &[],
                tints: &[],
                material: dock_mat.material.material(MaterialKind::All)?,
                opacity: 1.0,
                smoothness: 0.0,
                blur_levels: dock_mat.blur_levels,
            },
        ],
    )?;

    // Pass 2: layered glass nested on top (refracting the glass panels + wallpaper beneath)
    let digit_shapes = [clock_digits.shape()];
    let mut nested = vec![
        Group {
            shapes: &digit_shapes,
            shape_tags: &[],
            tints: &[],
            material: digits_mat.material.material(MaterialKind::All)?,
            opacity: 1.0,
            smoothness: 0.0,
            blur_levels: digits_mat.blur_levels,
        },
        Group {
            shapes: &union_pills,
            shape_tags: &[],
            tints: &[],
            material: pill_mat.material.material(MaterialKind::All)?,
            opacity: 1.0,
            smoothness: 14.0,
            blur_levels: pill_mat.blur_levels,
        },
        Group {
            shapes: std::slice::from_ref(&slider_shape),
            shape_tags: &[],
            tints: &[],
            material: pill_mat.material.material(MaterialKind::All)?,
            opacity: 1.0,
            smoothness: 0.0,
            blur_levels: pill_mat.blur_levels,
        },
    ];
    for i in 0..icon_count {
        nested.push(Group {
            shapes: std::slice::from_ref(&icon_shapes[i]),
            shape_tags: &[],
            tints: &[],
            material: icon_mats[i].material.material(MaterialKind::All)?,
            opacity: 1.0,
            smoothness: 0.0,
            blur_levels: icon_mats[i].blur_levels,
        });
    }
    frame.render_groups(&mut renderer, Backdrop::Current, &nested)?;

    // Crisp specular Fresnel rim + readable typography over finished optical glass
    let mut pixels = frame.into_pixels();
    apply_rim_highlight(&mut pixels, viewport, (bar_x, bar_y, bar_w, bar_h, 19.0), 0.58);
    apply_rim_highlight(&mut pixels, viewport, (clock_x, clock_y, clock_w, clock_h, 34.0), 0.62);
    apply_rim_highlight(&mut pixels, viewport, (cc_x, cc_y, cc_w, cc_h, 30.0), 0.56);
    apply_rim_highlight(&mut pixels, viewport, (spot_x, spot_y, spot_w, spot_h, 36.0), 0.68);
    apply_rim_highlight(&mut pixels, viewport, (dock_x, dock_y, dock_w, dock_h, 28.0), 0.64);
    apply_rim_highlight(&mut pixels, viewport, (cc_x + 24.0, pill_y_top, pill_w, pill_h, 28.0), 0.52);
    apply_rim_highlight(&mut pixels, viewport, (cc_x + 24.0 + pill_w + 18.0, pill_y_top, pill_w, pill_h, 28.0), 0.52);
    apply_rim_highlight(&mut pixels, viewport, (cc_x + 24.0, pill_y_bot, pill_w * 2.0 + 18.0, pill_h, 28.0), 0.52);
    apply_rim_highlight(&mut pixels, viewport, (cc_x + 24.0, cc_y + 26.0, cc_w - 48.0, 56.0, 28.0), 0.52);
    for i in 0..icon_count {
        let ix = dock_x + dock_pad_x + i as f64 * (icon_size + icon_gap);
        let iy = dock_y + (dock_h - icon_size) / 2.0;
        apply_rim_highlight(&mut pixels, viewport, (ix, iy, icon_size, icon_size, 15.0), 0.55);
    }

    let label_tone = match appearance {
        Appearance::Dark => [0.97, 0.95, 1.0],
        Appearance::Light => [0.14, 0.12, 0.20],
    };
    overlay_glyph_tint(&mut pixels, viewport, clock_label.shape(), label_tone, 0.92);
    overlay_glyph_tint(&mut pixels, viewport, spot_label.shape(), label_tone, 0.90);

    for (text, cx, cy, sz, mw, op) in [
        ("Wi-Fi", cc_x + 24.0 + pill_w / 2.0, pill_y_top + 22.0, 14.0, pill_w - 16.0, 0.90),
        ("Focus", cc_x + 24.0 + pill_w + 18.0 + pill_w / 2.0, pill_y_top + 22.0, 14.0, pill_w - 16.0, 0.90),
        ("Refraction  ·  28 px", cc_x + cc_w / 2.0, pill_y_bot + 22.0, 14.0, cc_w - 80.0, 0.90),
        ("Adaptive Contrast  ·  4.5:1", cc_x + cc_w / 2.0, cc_y + 48.0, 13.5, cc_w - 80.0, 0.88),
    ] {
        let lbl = shape_text(viewport, font, text, cx as f32, cy as f32, sz, mw as f32, false)?;
        overlay_glyph_tint(&mut pixels, viewport, lbl.shape(), label_tone, op);
    }

    let icon_glyphs = ["#", ">_", "O", "*", "♪", "+"];
    for (i, g) in icon_glyphs.into_iter().enumerate() {
        let ix = dock_x + dock_pad_x + i as f64 * (icon_size + icon_gap);
        let iy = dock_y + (dock_h - icon_size) / 2.0;
        let lbl = shape_text(viewport, font, g, (ix + icon_size / 2.0) as f32, (iy + 21.0) as f32, 20.0, 42.0, false)?;
        overlay_glyph_tint(&mut pixels, viewport, lbl.shape(), [1.0, 0.98, 1.0], 0.92);
    }

    let bar_left = shape_text(
        viewport,
        font,
        "Frost  ·  1  2  3",
        (bar_x + 92.0) as f32,
        (bar_y + 13.0) as f32,
        14.0,
        180.0,
        false,
    )?;
    let bar_right = shape_text(
        viewport,
        font,
        &format!("Liquid Glass  ·  {}", profile_name.to_uppercase()),
        (bar_x + bar_w - 116.0) as f32,
        (bar_y + 13.0) as f32,
        13.0,
        220.0,
        false,
    )?;
    overlay_glyph_tint(&mut pixels, viewport, bar_left.shape(), label_tone, 0.92);
    overlay_glyph_tint(&mut pixels, viewport, bar_right.shape(), [0.94, 0.77, 0.65], 0.92);

    save_frame(&out, viewport, &pixels, None)?;
    eprintln!(
        "rendered {} ({}x{}@{}x, profile={}, theme={}, gpu={})",
        out.display(),
        width,
        height,
        scale.factor(),
        profile_name,
        theme_name,
        renderer.device().unwrap_or_else(|_| "unknown".into())
    );
    Ok(())
}

fn cmd_panel(args: &[String]) -> Result<()> {
    let wallpaper = PathBuf::from(
        flag_value(args, "--wallpaper").ok_or("--wallpaper PATH is required")?,
    );
    let out = PathBuf::from(flag_value(args, "--out").ok_or("--out PATH is required")?);
    let role_name = flag_value(args, "--role").unwrap_or_else(|| "dock".into());
    let profile_name = flag_value(args, "--profile").unwrap_or_else(|| "frost".into());
    let theme_name = flag_value(args, "--theme").unwrap_or_else(|| "dark".into());
    let width: u32 = flag_value(args, "--width").unwrap_or_else(|| "640".into()).parse()?;
    let height: u32 = flag_value(args, "--height").unwrap_or_else(|| "96".into()).parse()?;
    let radius: f64 = flag_value(args, "--radius").unwrap_or_else(|| "28".into()).parse()?;
    let scale = parse_scale(&flag_value(args, "--scale").unwrap_or_else(|| "1".into()))?;

    let role = parse_role(&role_name)?;
    let spec = profile_spec(&profile_name)?;
    let appearance = parse_appearance(&theme_name)?;
    let viewport = Viewport::new(width, height, scale)?;
    let diffusion = match role {
        RecipeRole::Dock => spec.diffusion_dock,
        RecipeRole::Clear => spec.diffusion_clear,
        _ => spec.diffusion_regular,
    };
    let inset = 2.0;
    let pw = f64::from(width) - inset * 2.0;
    let ph = f64::from(height) - inset * 2.0;
    let panel = rect_shape(viewport, inset, inset, pw, ph, radius.min(ph / 2.0))?;
    let mat = SdrRecipe {
        role,
        appearance,
        dimensions: Dimensions { minimum: Some(ph), largest_area_minimum: Some(pw.min(ph)) },
        diffusion,
        tint: Some(tint_for(appearance, spec.tint_alpha)),
        style: BackgroundStyle { refraction_gain: spec.refraction_gain, key_fill_amount: None },
    }
    .build(viewport)?;

    let mut frame = Frame::new(viewport, load_backdrop(viewport, &wallpaper)?)?;
    let mut renderer = Renderer::new(viewport.pixels())?;
    frame.render_groups(
        &mut renderer,
        Backdrop::Current,
        &[Group {
            shapes: &[panel],
            shape_tags: &[],
            tints: &[],
            material: mat.material.material(MaterialKind::All)?,
            opacity: 1.0,
            smoothness: 0.0,
            blur_levels: mat.blur_levels,
        }],
    )?;
    let mut pixels = frame.into_pixels();
    apply_rim_highlight(&mut pixels, viewport, (inset, inset, pw, ph, radius.min(ph / 2.0)), 0.58);
    save_frame(&out, viewport, &pixels, Some((inset, inset, pw, ph, radius.min(ph / 2.0))))?;
    eprintln!("rendered panel {} ({}x{}, role={})", out.display(), width, height, role_name);
    Ok(())
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let res = match args.first().map(String::as_str) {
        Some("showcase") => cmd_showcase(&args[1..]),
        Some("panel") => cmd_panel(&args[1..]),
        _ => Err("usage: frost-liquid-render <showcase|panel> --wallpaper PATH --out PATH [options]".into()),
    };
    if let Err(err) = res {
        eprintln!("frost-liquid-render: {err}");
        std::process::exit(1);
    }
}
