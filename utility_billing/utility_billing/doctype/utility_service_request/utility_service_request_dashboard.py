def get_data():
    return {
        "fieldname": "utility_service_request",
        "internal_links": {"Customer": "customer"},
        "transactions": [
            {
                "label": "Customer",
                "items": [
                    "Customer",
                ],
            },
            {
                "label": "Sales",
                "items": [
                    "Quotation",
                    "Sales Order",
                    "Sales Invoice",
                ],
            },
            {
                "label": "Project",
                "items": [
                    "Issue",
                ],
            },
            {
                "label": "Material",
                "items": [
                    "BOM",
                ],
            },
            {
                "label": "Meter",
                "items": [
                    "Warranty Claim",
                    "Meter Reading",
                ],
            },
            {
                "label": "Billing",
                "items": [
                    "Utility Bill Structure Assignment",
                ],
            },
            {
                "label": "Contract Management",
                "items": [
                    "Contract",
                ],
            },
        ],
    }
