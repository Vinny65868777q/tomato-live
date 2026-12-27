def classify_delay(facts):

    status = facts["status"]

    if status == "DELIVERED":
        return {
            "code": "NO_ACTIVE_DELAY",
            "reason": "The order has been delivered."
        }

    if status == "CANCELLED":
        return {
            "code": "ORDER_CANCELLED",
            "reason": "The order has been cancelled."
        }

    if not facts["paid"]:
        return {
            "code": "PAYMENT_PENDING",
            "reason": "Payment has not been confirmed."
        }

    if status == "PLACED":
        return {
            "code": "RESTAURANT_ACCEPTANCE_PENDING",
            "reason": "The restaurant has not accepted the order yet."
        }

    if status == "ACCEPTED":
        return {
            "code": "FOOD_PREPARATION",
            "reason": "The restaurant is preparing the food."
        }

    if status == "READY" and not facts["rider_assigned"]:
        return {
            "code": "RIDER_ASSIGNMENT_PENDING",
            "reason": "A delivery rider has not yet been assigned."
        }

    if facts["rider_online"] is False:
        return {
            "code": "RIDER_LOCATION_UNAVAILABLE",
            "reason": "Recent rider location updates are unavailable."
        }

    if status == "READY":
        return {
            "code": "AWAITING_PICKUP",
            "reason": "A rider is assigned but has not collected the food."
        }

    if status == "PICKED_UP":
        return {
            "code": "DELIVERY_IN_PROGRESS",
            "reason": "The rider has collected the food."
        }

    return {
        "code": "UNKNOWN",
        "reason": "Insufficient information to identify the cause."
    }