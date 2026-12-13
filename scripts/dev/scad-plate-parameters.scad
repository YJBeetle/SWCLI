width_mm = 40;
height_mm = 20;
depth_mm = 1;
mid_z_mm = 0.5;
offset_mm = 12;
radius_mm = 3;
cut_mm = 3;
difference() {
    translate([0, 0, mid_z_mm]) cube([width_mm, height_mm, depth_mm], center=true);
    translate([offset_mm, 0, -1]) cylinder(h=cut_mm, r=radius_mm, center=false);
    translate([-offset_mm, 0, -1]) cylinder(h=cut_mm, r=radius_mm, center=false);
}
