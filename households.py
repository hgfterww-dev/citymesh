"""Daily labour allocation, disposable income and demand feedback in integer units."""


def staff(state):
    # The industrial cohort runs the municipal plants and new factories.
    x = state["extensions"]
    required = max(1, (x["base"] * 20 + 99) // 100) + sum(x["assets"]["jobs"]) // 2
    industrial = min(required, (state["employed"] + 1) // 2)
    return industrial, required


def settle(city, service):
    s = city.s
    x = s["extensions"]
    d = x["daily"]
    industrial, required = staff(s)
    services = s["employed"] - industrial
    jobseekers = s["labourForce"] - s["employed"]
    productivity = 3000 + 7 * service // 10
    # Gross payroll is the rounded sum of wages before withholding.
    pay = industrial * 2100
    if "shiftRates" in d:
        # Assign industrial workers to power, pumps and factories exactly once.
        paid = 0
        for i, k in enumerate(("electricity", "water", "goods")):
            crew = industrial * (i + 1) // 3 - industrial * i // 3
            paid += crew * d["shiftRates"].get(k, 10000) // 10000
        d["strikers"] = industrial - paid
        pay = paid * 2100
    gross = (
        (pay + services * 1650)
        * productivity
        * d.get("productivity", 10000)
        // 100000000
    )
    receipt = city.pay("tax", gross * s["taxRateBasisPoints"] // 10000, "Payroll")
    tax = receipt["amountCents"] if receipt else 0
    requested = jobseekers * 400 if x.get("relief") else 0
    benefit = min(requested, s["treasuryCents"])
    city.pay("subsidy", -benefit, "Jobseeker support")
    population = s["population"]
    housed = min(population, s["housingCapacity"])
    rent = 150 + 150 * min(15000, population * 10000 // s["housingCapacity"]) // 10000
    tariff = x["transit"]
    riders = (
        sum(
            min(r["workers"], tariff["seats"])
            for r in x["routes"]
            if sorted([r["origin"], r["destination"]]) in x["lines"]
        )
        if x["upkeepPaid"]
        else 0
    )
    transit = (x["commuters"] - riders) * tariff["privateCents"] + riders * tariff[
        "fareCents"
    ]
    essentials = rent * housed + transit + 250 * population
    net = gross - tax + benefit
    surplus = max(0, net - essentials)
    # One discretionary unit per person at most. Tomorrow's basic demand remains intact.
    discretionary = min(10000, surplus * 10000 // (population * 300))
    hardship = max(0, essentials - net) * 10000 // essentials
    x["households"] = dict(
        day=s["tick"],
        population=population,
        industrial=industrial,
        required=required,
        services=services,
        jobseekers=jobseekers,
        dependants=population - s["labourForce"],
        crossDistrict=x["commuters"],
        riders=riders,
        transitCents=transit,
        rentPerResidentCents=rent,
        grossCents=gross,
        netCents=net,
        essentialsCents=essentials,
        disposableCents=surplus,
        uncoveredCents=max(0, essentials - net),
        discretionaryBasisPoints=discretionary,
        hardshipBasisPoints=hardship,
        requestedCents=requested,
    )
    d.update(
        taxCents=tax,
        subsidyCents=benefit,
        payrollWorkers=(s["employed"] - d.get("strikers", 0)) if gross else 0,
        closingCents=s["treasuryCents"],
    )
    return hardship
