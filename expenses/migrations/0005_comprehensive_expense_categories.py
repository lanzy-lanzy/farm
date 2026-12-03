from django.db import migrations


COMPREHENSIVE_CATEGORIES = [
    ("Electricity", "Power bills, brooder lamps, fans, and lighting"),
    ("Water", "Water bills, pump operation, and drinking water supply"),
    ("Fuel - Gasoline", "Gasoline for farm motorcycles, trimmers, and generators"),
    ("Fuel - Diesel", "Diesel for delivery vehicles and backup generators"),
    ("Feeds", "Starter, grower, layer, and finisher poultry feeds"),
    ("Medicine & Vaccines", "Antibiotics, vaccines, and veterinary medicines"),
    ("Vitamins & Supplements", "Electrolytes, multivitamins, and boosters"),
    ("Labor & Wages", "Caretaker salaries, daily labor, and allowances"),
    ("Transportation & Delivery", "Freight, hauling, and delivery transport costs"),
    ("Packaging & Egg Trays", "Egg trays, cartons, sacks, and wrapping supplies"),
    ("Equipment & Tools", "Feeders, drinkers, cages, crates, and farm tools"),
    ("Repairs & Maintenance", "Coop repairs, plumbing, electrical, and vehicle upkeep"),
    ("Cleaning & Disinfectants", "Sanitizers, lime, detergents, and biosecurity supplies"),
    ("Bedding & Litter", "Rice hulls, wood shavings, and litter materials"),
    ("Utilities & Internet", "Phone load, internet, and general utility fees"),
    ("Rent & Lease", "Land, warehouse, or facility rental"),
    ("Permits, Taxes & Fees", "Business permits, barangay clearances, and local taxes"),
    ("Miscellaneous / Other", "Other operational farm expenses"),
]


def seed_comprehensive_expense_categories(apps, schema_editor):
    ExpenseCategory = apps.get_model("expenses", "ExpenseCategory")
    for name, desc in COMPREHENSIVE_CATEGORIES:
        ExpenseCategory.objects.get_or_create(name=name, defaults={"description": desc})


class Migration(migrations.Migration):
    dependencies = [
        ("expenses", "0004_expenserecord_spent_by"),
    ]

    operations = [
        migrations.RunPython(seed_comprehensive_expense_categories, migrations.RunPython.noop),
    ]
