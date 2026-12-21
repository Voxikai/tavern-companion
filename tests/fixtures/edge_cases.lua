-- Hand-written SavedVariables covering what WoW can write and a few things it never should.

TavernDB = {
	["ver"] = "0.1.1",
	["ratings"] = {
		["abc1230001"] = {
			["rid"] = "abc1230001",
			["bid"] = "abc120000f",
			["from"] = "B0123456789abcdef",
			["to"] = "Bfedcba9876543210",
			["v"] = "b",
			["svc"] = "carry",
			["t"] = 1796000000,
			["why"] = "said \"brb\" \\ left\nfor good",
		},
	},
	["weird"] = {
		1, 2.5, -3, 1e3, 0x1F, -0.25, true, false, nil, "x", -- [1..10]
		[11] = 'single \'quoted\'',
		[12] = [[long
string]],
		[13] = [==[with ]] inside]==],
		["nested"] = { { { "deep" } } },
		["\226\156\147"] = "utf8 key",
		[1.0e1] = "float key replaces 10",
		emptyname = {},
	},
	--[[ a long
	comment ]]
	["done"] = {
	},
}
TavernCharDB = nil
OtherAddonDB = { ["n"] = -inf }
