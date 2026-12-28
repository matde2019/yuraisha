from datetime import date, datetime, timedelta
from flask import flash, redirect, render_template, request, url_for
from mysql.connector import Error

from app.route_support import *

BOX_RATIOS = {
    "1": {
        "label": "Box",
        "box_size_kg": 1.0,
        "units_per_box": 17,
        "package_label": "Plastic Packs",
        "box_label": "Empty Boxes",
    },
}

def compute_usage_context(cursor, form_data=None, is_post=False):
    oil = {"quantity": 0, "quantity_str": "0"}
    package = {"quantity": 0, "quantity_str": "0"}
    box = {"quantity": 0, "quantity_str": "0"}

    result = None
    production_readiness = []

    selected_box_size = (form_data.get("box_size", "1") if form_data else "1")
    selected_ratio = BOX_RATIOS.get(selected_box_size, BOX_RATIOS["1"])

    input_values = {"oil": 0, "package": 0, "boxes": 0}

    cursor.execute("SELECT material_name, current_quantity FROM tbl_material")
    materials = cursor.fetchall()
    for mat in materials:
        if mat["material_name"] == "Cooking Oil (Kg)":
            oil["quantity"] = float(mat["current_quantity"])
            oil["quantity_str"] = f"{oil['quantity']:,.0f}"
        elif mat["material_name"] == "Plastic Packs":
            package["quantity"] = float(mat["current_quantity"])
            package["quantity_str"] = f"{package['quantity']:,.0f}"
        elif mat["material_name"] == "Empty Boxes":
            box["quantity"] = float(mat["current_quantity"])
            box["quantity_str"] = f"{box['quantity']:,.0f}"

    ratio = selected_ratio
    oil_needed = ratio["box_size_kg"] * ratio["units_per_box"]
    possible_by_oil = int(oil["quantity"] / oil_needed) if oil_needed else 0
    possible_by_package = int(package["quantity"] / ratio["units_per_box"]) if ratio["units_per_box"] else 0
    possible_by_boxes = int(box["quantity"])
    capacity = min(possible_by_oil, possible_by_package, possible_by_boxes)

    capacity_options = {
        "Cooking oil": possible_by_oil,
        ratio["package_label"]: possible_by_package,
        ratio["box_label"]: possible_by_boxes,
    }
    minimum_capacity = min(capacity_options.values())
    limiting_factor = ", ".join(
        name for name, available in capacity_options.items() if available == minimum_capacity
    )
    if len(set(capacity_options.values())) == 1:
        limiting_factor = "Balanced"

    production_readiness.append(
        {
            "size": "1",
            "label": ratio["label"],
            "capacity": capacity,
            "limiting_factor": limiting_factor,
            "oil_needed": oil_needed,
            "package_label": ratio["package_label"],
            "package_needed": ratio["units_per_box"],
            "box_label": ratio["box_label"],
            "status": "Ready" if capacity > 0 else "Blocked",
        }
    )

    if not is_post or not form_data:
        input_values["oil"] = f"{int(oil['quantity']):,}"
        input_values["package"] = f"{int(package['quantity']):,}"
        input_values["boxes"] = f"{int(box['quantity']):,}"
    else:
        input_values["oil"] = form_data.get("available_oil", "").strip()
        input_values["package"] = form_data.get("available_package", "").strip()
        input_values["boxes"] = form_data.get("available_boxes", "").strip()

        input_oil_raw = input_values["oil"].replace(",", "")
        input_package_raw = input_values["package"].replace(",", "")
        input_boxes_raw = input_values["boxes"].replace(",", "")

        try:
            avail_oil = float(input_oil_raw)
            avail_package = float(input_package_raw)
            avail_boxes = float(input_boxes_raw)
            if avail_oil < 0 or avail_package < 0 or avail_boxes < 0:
                raise ValueError("Available quantities cannot be negative.")
        except ValueError:
            flash("Please enter valid non-negative numbers.", "danger")
        else:
            est_by_oil = int(avail_oil / oil_needed) if oil_needed else 0
            est_by_pkg = int(avail_package / ratio["units_per_box"]) if ratio["units_per_box"] else 0
            est_by_box = int(avail_boxes)
            estimated_output = min(est_by_oil, est_by_pkg, est_by_box)

            oil_used = estimated_output * oil_needed
            pkg_used = estimated_output * ratio["units_per_box"]
            box_used = estimated_output

            est_opts = {
                "Cooking oil": est_by_oil,
                ratio["package_label"]: est_by_pkg,
                ratio["box_label"]: est_by_box,
            }
            min_est = min(est_opts.values())
            est_limiting = ", ".join(k for k, v in est_opts.items() if v == min_est)
            if len(set(est_opts.values())) == 1:
                est_limiting = "Balanced"

            result = {
                "estimated_output": f"{estimated_output:,}",
                "max_boxes_from_oil": f"{est_by_oil:,}",
                "days_remaining": f"{(avail_oil / 8500.0):.1f}",
                "full_days": int(avail_oil // 8500),
                "oil_used": f"{oil_used:,.0f}",
                "package_used": f"{pkg_used:,}",
                "boxes_used": f"{box_used:,}",
                "remaining_oil": f"{avail_oil - oil_used:,.0f}",
                "remaining_package": f"{avail_package - pkg_used:,.0f}",
                "remaining_boxes": f"{avail_boxes - box_used:,.0f}",
                "limiting_factor": est_limiting,
                "box_label": ratio["label"],
                "package_label": ratio["package_label"],
                "box_material_label": ratio["box_label"],
            }

    return {
        "oil": oil,
        "result": result,
        "box_ratios": BOX_RATIOS,
        "selected_box_size": selected_box_size,
        "selected_ratio": selected_ratio,
        "selected_package_stock": package,
        "selected_box_stock": box,
        "input_values": input_values,
        "production_readiness": production_readiness,
        "recent_calculations": [],
        "usage_options": {
            size: {
                "label": r["label"],
                "box_size_kg": r["box_size_kg"],
                "units_per_box": r["units_per_box"],
                "package_label": r["package_label"],
                "package_quantity": package["quantity"],
                "package_quantity_str": package["quantity_str"],
                "box_label": r["box_label"],
                "box_quantity": box["quantity"],
                "box_quantity_str": box["quantity_str"],
            }
            for size, r in BOX_RATIOS.items()
        },
    }


def register_routes(main):
    @main.route("/usage", methods=["GET", "POST"])
    @login_required
    def usage():
        return redirect(url_for("main.inventory") + "#usage-calculation")
        oil = {"quantity": 0, "quantity_str": "0"}
        package = {"quantity": 0, "quantity_str": "0"}
        box = {"quantity": 0, "quantity_str": "0"}
        
        result = None
        production_readiness = []
        
        selected_box_size = request.form.get("box_size", "1")
        selected_ratio = BOX_RATIOS.get(selected_box_size, BOX_RATIOS["1"])
        
        input_values = {
            "oil": 0,
            "package": 0,
            "boxes": 0,
        }
    
        try:
            with db_cursor() as (connection, cursor):
                cursor.execute("SELECT material_name, current_quantity FROM tbl_material")
                materials = cursor.fetchall()
                for mat in materials:
                    if mat["material_name"] == "Cooking Oil (Kg)":
                        oil["quantity"] = float(mat["current_quantity"])
                        oil["quantity_str"] = f"{oil['quantity']:,.0f}"
                    elif mat["material_name"] == "Plastic Packs":
                        package["quantity"] = float(mat["current_quantity"])
                        package["quantity_str"] = f"{package['quantity']:,.0f}"
                    elif mat["material_name"] == "Empty Boxes":
                        box["quantity"] = float(mat["current_quantity"])
                        box["quantity_str"] = f"{box['quantity']:,.0f}"
                        
                # Determine capacity
                ratio = selected_ratio
                oil_needed = ratio["box_size_kg"] * ratio["units_per_box"]
                possible_by_oil = int(oil["quantity"] / oil_needed) if oil_needed else 0
                possible_by_package = int(package["quantity"] / ratio["units_per_box"]) if ratio["units_per_box"] else 0
                possible_by_boxes = int(box["quantity"])
                capacity = min(possible_by_oil, possible_by_package, possible_by_boxes)
                
                capacity_options = {
                    "Cooking oil": possible_by_oil,
                    ratio["package_label"]: possible_by_package,
                    ratio["box_label"]: possible_by_boxes,
                }
                minimum_capacity = min(capacity_options.values())
                limiting_factor = ", ".join(
                    name for name, available in capacity_options.items() if available == minimum_capacity
                )
                if len(set(capacity_options.values())) == 1:
                    limiting_factor = "Balanced"
                    
                production_readiness.append(
                    {
                        "size": "1",
                        "label": ratio["label"],
                        "capacity": capacity,
                        "limiting_factor": limiting_factor,
                        "oil_needed": oil_needed,
                        "package_label": ratio["package_label"],
                        "package_needed": ratio["units_per_box"],
                        "box_label": ratio["box_label"],
                        "status": "Ready" if capacity > 0 else "Blocked",
                    }
                )
                
                if request.method == "GET":
                    input_values["oil"] = f"{int(oil['quantity']):,}"
                    input_values["package"] = f"{int(package['quantity']):,}"
                    input_values["boxes"] = f"{int(box['quantity']):,}"
                else:
                    input_values["oil"] = request.form.get("available_oil", "").strip()
                    input_values["package"] = request.form.get("available_package", "").strip()
                    input_values["boxes"] = request.form.get("available_boxes", "").strip()
                    
                if request.method == "POST":
                    action = request.form.get("action", "calculate")
                    input_oil_raw = input_values["oil"].replace(",", "")
                    input_package_raw = input_values["package"].replace(",", "")
                    input_boxes_raw = input_values["boxes"].replace(",", "")
                    
                    input_oil = float(input_oil_raw) if input_oil_raw else 0.0
                    input_package = float(input_package_raw) if input_package_raw else 0.0
                    input_boxes = float(input_boxes_raw) if input_boxes_raw else 0.0
                    
                    # Format inputs back for rendering
                    input_values["oil"] = f"{int(input_oil):,}"
                    input_values["package"] = f"{int(input_package):,}"
                    input_values["boxes"] = f"{int(input_boxes):,}"
                    
                    units_per_box = selected_ratio["units_per_box"]
                    oil_ratio = selected_ratio["box_size_kg"] * units_per_box
                    package_ratio = selected_ratio["units_per_box"]
                    
                    possible_by_oil = int(input_oil / oil_ratio) if oil_ratio else 0
                    possible_by_package = int(input_package / package_ratio) if package_ratio else 0
                    possible_by_boxes = int(input_boxes)
                    
                    estimated_output = min(possible_by_oil, possible_by_package, possible_by_boxes)
                    remaining_oil = max(input_oil - (estimated_output * oil_ratio), 0)
                    remaining_package = max(input_package - (estimated_output * package_ratio), 0)
                    remaining_boxes = max(input_boxes - estimated_output, 0)
                    
                    capacity_options = {
                        "Oil": possible_by_oil,
                        ratio["package_label"]: possible_by_package,
                        "Boxes": possible_by_boxes,
                    }
                    minimum_capacity = min(capacity_options.values())
                    limiting_factor = ", ".join(
                        name for name, cap in capacity_options.items() if cap == minimum_capacity
                    )
                    if len(set(capacity_options.values())) == 1:
                        limiting_factor = "Balanced"

                    result = {
                        "estimated_output": f"{estimated_output:,}",
                        "estimated_output_raw": estimated_output,
                        "remaining_oil": remaining_oil,
                        "remaining_package": remaining_package,
                        "remaining_boxes": remaining_boxes,
                        "limiting_factor": limiting_factor,
                        "input_oil": input_oil,
                        "input_package": input_package,
                        "input_boxes": input_boxes,
                        "box_label": selected_ratio["label"],
                        "oil_ratio": oil_ratio,
                        "package_ratio": package_ratio,
                        "package_label": ratio["package_label"],
                        "box_stock_label": ratio["box_label"],
                        "units_per_box": units_per_box,
                    }
        except ValueError as exc:
            flash(str(exc), "danger")
        except Error:
            flash("Error calculating usage.", "danger")
    
        return render_template(
            "usage.html",
            oil=oil,
            result=result,
            box_ratios=BOX_RATIOS,
            selected_box_size=selected_box_size,
            selected_ratio=selected_ratio,
            selected_package_stock=package,
            selected_box_stock=box,
            input_values=input_values,
            production_readiness=production_readiness,
            recent_calculations=[],
            usage_options={
                size: {
                    "label": r["label"],
                    "box_size_kg": r["box_size_kg"],
                    "units_per_box": r["units_per_box"],
                    "package_label": r["package_label"],
                    "package_quantity": package["quantity"],
                    "package_quantity_str": package["quantity_str"],
                    "box_label": r["box_label"],
                    "box_quantity": box["quantity"],
                    "box_quantity_str": box["quantity_str"],
                }
                for size, r in BOX_RATIOS.items()
            },
        )
    
    @main.route("/usage/history")
    @login_required
    def usage_history():
        return redirect(url_for("main.usage"))
