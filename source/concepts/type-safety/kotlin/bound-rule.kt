package rules

enum class Region { North, South }
enum class RegionField { Origin, Destination }
data class Shipment(val origin: Region, val destination: Region)
data class RegionEquals(val expected: Region)
enum class Decision { Match, NoMatch }

sealed interface Plan {
    val rule: RegionEquals
    fun evaluate(shipment: Shipment): Decision
}

class Registry(field: RegionField) {
    private val descriptor = Descriptor(field)

    private class Descriptor(private val field: RegionField) {
        fun read(shipment: Shipment): Region = when (field) {
            RegionField.Origin -> shipment.origin
            RegionField.Destination -> shipment.destination
        }
    }

    private inner class Bound(override val rule: RegionEquals) : Plan {
        override fun evaluate(shipment: Shipment): Decision =
            when (descriptor.read(shipment) == rule.expected) {
                true -> Decision.Match
                false -> Decision.NoMatch
            }
    }

    fun bind(rule: RegionEquals): Plan = Bound(rule)
}

fun plans(origin: Registry, destination: Registry): ShippingPlans {
    val north = RegionEquals(Region.North)
    return ShippingPlans(origin.bind(north), destination.bind(north))
}

data class ShippingPlans(val origin: Plan, val destination: Plan)
