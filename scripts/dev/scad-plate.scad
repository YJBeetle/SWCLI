difference() {
    translate([0, 0, 0.5]) cube([40, 20, 1], center=true);
    translate([12, 0, -1]) cylinder(h=3, r=3, center=false);
    translate([-12, 0, -1]) cylinder(h=3, r=3, center=false);
}
